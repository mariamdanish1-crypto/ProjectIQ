"""ProjectIQ: schedule progress monitoring with an AI agent. Streamlit app."""
import hashlib
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import streamlit as st

from projectiq import analysis, charts, importer, ui
from projectiq.agent import Ctx, run_agent
from projectiq.ai import ask_schedule, summarize_schedule
from projectiq.analysis import Cfg
from projectiq.analytics import project_metrics
from projectiq.compare import compare_uploads
from projectiq.database import (add_lesson, add_risk, delete_project, delete_upload, get_project, init_db, latest_ai_output, list_lessons,
                                list_projects, list_risks, list_snapshots, load_activities, save_ai_output, save_project, update_ai_output,
                                update_upload_meta)
from projectiq.pdf_report import build_project_pdf
from projectiq.summary import DELAYED_PP, derive_status, snapshot_summary

st.set_page_config(page_title="ProjectIQ", page_icon="📊", layout="wide")
ui.apply_theme()
init_db()

PAGES = ["Portfolio Dashboard", "Project Repository", "Project Dashboard", "Compare", "Progress Monitoring", "Schedule Agent", "Risk & Issues", "Lessons Learned"]
ICONS = {"Portfolio Dashboard": "📊", "Project Repository": "🗂️", "Project Dashboard": "🎯", "Compare": "⚖️", "Progress Monitoring": "📈",
         "Schedule Agent": "🤖", "Risk & Issues": "⚠️", "Lessons Learned": "💡"}
STATUS_LIST = ["Not Started", "Ongoing", "On Hold", "Completed", "Cancelled"]
STAGE_LIST = ["Initiation", "Planning", "Engineering", "Procurement", "Construction", "Commissioning", "Handover", "Closeout"]
SV_BG = {"bad": "#FECACA", "warn": "#FDE68A", "good": "#BBF7D0"}
RAG_BG = {"Behind": SV_BG["bad"], "Watch": SV_BG["warn"], "On Track": SV_BG["good"], "Ahead": SV_BG["good"], "Complete": SV_BG["good"]}
SEV_BG = {"High": SV_BG["bad"], "Medium": SV_BG["warn"], "Low": "#E5E7EB", "Info": "#EEF2FF"}


# =============================================================================== helpers
def goto(page):
    """Callback for buttons that jump to another page."""
    st.session_state["nav"] = page


def stretch(fn, *a, **k):
    """Full-width display that works on older and newer Streamlit versions."""
    try:
        return fn(*a, width="stretch", **k)
    except TypeError:
        return fn(*a, use_container_width=True, **k)


def show_chart(fig, key):
    stretch(st.plotly_chart, fig, key=key, config=charts.CFG)


def show_table(df, key, height=None, max_rows=1500):
    if df is None or df.empty:
        st.info("No records for the current selection.")
        return
    view = df.head(max_rows)
    fmt = {}
    for c, dt in view.dtypes.items():
        if pd.api.types.is_datetime64_any_dtype(dt):
            fmt[c] = lambda v: "-" if pd.isna(v) else v.strftime("%d-%b-%Y")
        elif pd.api.types.is_float_dtype(dt):
            fmt[c] = "{:,.2f}" if str(c) == "SPI" else "{:,.0f}" if "(d)" in str(c) else "{:,.1f}"
    sty = view.style.format(fmt, na_rep="-")
    for c in view.columns:
        n = str(c)
        if n == "Variance (pp)":
            sty = sty.map(lambda v: "" if pd.isna(v) else f"background-color:{SV_BG['bad'] if v < -5 else SV_BG['warn'] if v < -1 else SV_BG['good'] if v > 1 else ''}", subset=[c])
        elif n == "Status":
            sty = sty.map(lambda v: f"background-color:{RAG_BG.get(v, '')}" if v in RAG_BG else "", subset=[c])
        elif n == "Criticality":
            sty = sty.map(lambda v: f"background-color:{SV_BG['bad'] if v == 'Critical' else SV_BG['warn'] if v == 'Near-critical' else ''}", subset=[c])
        elif n == "Severity":
            sty = sty.map(lambda v: f"background-color:{SEV_BG.get(v, '')}", subset=[c])
    kw = {"height": height} if height else {}
    stretch(st.dataframe, sty, hide_index=True, key=key, **kw)
    if len(df) > max_rows:
        st.caption(f"Showing the first {max_rows:,} of {len(df):,} rows. The Excel report has all rows.")


def n(v, nd=1, suffix=""):
    return "n/a" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:,.{nd}f}{suffix}"


@st.cache_data(show_spinner="Reading the file...", max_entries=3)
def cached_read(blob, filename):
    return importer.read_file(blob, filename)


@st.cache_data(show_spinner="Loading the schedule...", max_entries=8)
def get_prepared(uid, pid, data_date, tol=1.0, behind=5.0, crit=0.0, near=10.0):
    acts = load_activities(pid, uid)
    return acts, analysis.prepare(acts, data_date, Cfg(tol, behind, crit, near))


def full_metrics(e, data_date):
    """Progress numbers for the whole schedule, with baseline finish and finish slip."""
    m = project_metrics(e, data_date)
    bf = e["baseline_finish_dt"].dropna().max() if "baseline_finish_dt" in e else None
    ff = pd.to_datetime(m["forecast_finish"], errors="coerce") if m.get("forecast_finish") else None
    m["baseline_finish"] = bf.strftime("%Y-%m-%d") if bf is not None and pd.notna(bf) else None
    m["finish_slip_days"] = (ff - bf).days if (bf is not None and ff is not None and pd.notna(bf) and pd.notna(ff)) else None
    return m


# =============================================================================== global data (one fetch per run)
projects = list_projects()
all_snaps = list_snapshots()
risks_all = list_risks()
by_proj = {}
for s in all_snaps:
    by_proj.setdefault(s["project_id"], []).append(s)
for pid_, lst in by_proj.items():
    lst.sort(key=lambda u: (str(u.get("data_date") or ""), u["upload_id"]), reverse=True)   # newest data date first
pmap = {p["project_id"]: p for p in projects}
open_risks = {}
for r in risks_all:
    if str(r.get("status")) in ("Open", "In Progress"):
        open_risks[r.get("project_id")] = open_risks.get(r.get("project_id"), 0) + 1


def latest_snap(pid):
    return by_proj.get(pid, [None])[0]


def summary_of(pid):
    s = latest_snap(pid)
    return (s or {}).get("summary")


def status_of(p):
    return p.get("status_override") or derive_status(summary_of(p["project_id"]))


def name_of(pid):
    return pmap.get(pid, {}).get("project_name", pid)


# =============================================================================== sidebar
if "pending_nav" in st.session_state:
    st.session_state["nav"] = st.session_state.pop("pending_nav")
if "pending_active" in st.session_state:
    st.session_state["active_pid"] = st.session_state.pop("pending_active")
pids = [p["project_id"] for p in projects]
if pids and st.session_state.get("active_pid") not in pids:
    st.session_state["active_pid"] = pids[0]

with st.sidebar:
    st.markdown(ui.brand(), unsafe_allow_html=True)
    st.radio("Navigation", PAGES, key="nav", format_func=lambda p: f"{ICONS[p]}  {p}", label_visibility="collapsed")
    st.markdown("---")
    st.markdown('<div class="side-lbl">Active project</div>', unsafe_allow_html=True)
    if pids:
        st.selectbox("Active project", pids, key="active_pid", format_func=name_of, label_visibility="collapsed")
    else:
        st.caption("No projects yet.")
    st.markdown('<div class="side-lbl">Upload P6 (.xer) / MS Project (.xml)</div>', unsafe_allow_html=True)
    upload = st.file_uploader("Upload schedule", type=["xer", "xml"], key=f"up_{st.session_state.get('up_n', 0)}", label_visibility="collapsed")
    d1, d2 = st.columns(2)
    load_demo_clicked = d1.button("Load demo", key="btn_load_demo")
    clear_demo_clicked = d2.button("Clear demo", key="btn_clear_demo")
    st.markdown('<div class="side-cap">Facts, calculations and observations are labelled separately.</div>', unsafe_allow_html=True)

page = st.session_state.get("nav", PAGES[0])
active = st.session_state.get("active_pid")

if load_demo_clicked:
    with st.spinner("Creating demo projects..."):
        try:
            made = importer.load_demo()
            st.session_state["flash"] = f"Demo data loaded: {made} new demo project(s)." if made else "The demo projects are already loaded."
            st.session_state["pending_active"] = "D001"
        except Exception as ex:
            st.session_state["flash_err"] = f"Could not load the demo: {ex}"
    st.rerun()
if clear_demo_clicked:
    with st.spinner("Removing demo projects..."):
        try:
            st.session_state["flash"] = f"Removed {importer.clear_demo()} demo project(s)."
        except Exception as ex:
            st.session_state["flash_err"] = f"Could not clear the demo: {ex}"
    st.rerun()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))
if "flash_err" in st.session_state:
    st.error(st.session_state.pop("flash_err"))

# ---------------------------------------------------------------- import panel (shown while a file is attached)
if upload is not None:
    blob = upload.getvalue()
    fh = hashlib.sha1(blob).hexdigest()[:10]
    with st.container(border=True):
        st.markdown("**Import schedule**")
        try:
            imp_df, imp_meta = cached_read(blob, upload.name)
        except Exception as ex:
            imp_df, imp_meta = None, None
            st.error(f"This file could not be read: {ex}")
        if imp_df is not None:
            det_name = imp_meta.get("project_name") or upload.name.rsplit(".", 1)[0]
            det_date = pd.to_datetime(imp_meta.get("data_date"), errors="coerce")
            st.caption(f"{imp_meta.get('source_type')} · {len(imp_df):,} activities"
                       + ("" if pd.notna(det_date) else " · no data date found in the file, please choose it"))
            c1, c2 = st.columns(2)
            imp_name = c1.text_input("Project name", value=det_name, key=f"imp_name_{fh}")
            imp_dd = c2.date_input("Data date", value=det_date.date() if pd.notna(det_date) else date.today(), key=f"imp_dd_{fh}")
            exists = [p for p in projects if p["project_name"].strip().lower() == imp_name.strip().lower()]
            st.caption(f"A project named '{exists[0]['project_name']}' exists. This file will be added as a new snapshot (history is kept)." if exists
                       else "A new project will be created from this file.")
            b1, b2, _ = st.columns([1, 1, 3])
            if b1.button("Save snapshot", type="primary", key=f"imp_save_{fh}"):
                if not imp_name.strip():
                    st.error("Project name is required.")
                else:
                    with st.spinner("Saving the schedule. A large file can take a minute..."):
                        try:
                            pid_new, uid_new, summ = importer.import_snapshot(imp_df, imp_meta, upload.name, blob, imp_name.strip(), imp_dd.isoformat())
                            st.session_state["pending_active"] = pid_new
                            st.session_state["pending_nav"] = "Project Dashboard"
                            st.session_state["up_n"] = st.session_state.get("up_n", 0) + 1
                            st.session_state["flash"] = f"Saved {len(imp_df):,} activities for '{imp_name.strip()}' (data date {imp_dd:%d-%b-%Y})."
                            st.rerun()
                        except Exception as ex:
                            if "rerun" in type(ex).__name__.lower():
                                raise
                            st.error(f"Import failed: {ex}")
            if b2.button("Cancel", key=f"imp_cancel_{fh}"):
                st.session_state["up_n"] = st.session_state.get("up_n", 0) + 1
                st.rerun()


# =============================================================================== pages
def page_portfolio():
    ui.page_title("Portfolio Dashboard", "Executive view across all project records")
    if not projects:
        st.info("No projects yet. Upload a P6 or MS Project file in the sidebar, or click **Load demo** to explore with sample projects.")
        return
    rows = []
    for p in projects:
        s = summary_of(p["project_id"]) or {}
        rows.append({"ID": p["project_id"], "Project": p["project_name"], "Status": status_of(p), "Progress %": s.get("actual"), "Planned %": s.get("planned"),
                     "Variance (pts)": s.get("variance"), "Forecast slip (d)": s.get("slip_days"), "Open risks": open_risks.get(p["project_id"], 0)})
    df = pd.DataFrame(rows)
    cnt = df["Status"].value_counts().to_dict()
    delayed = df[(df["Variance (pts)"].notna()) & (df["Variance (pts)"] < -DELAYED_PP) & (df["Status"] != "Completed")]
    budget = sum(float(p.get("budget") or 0) for p in projects)
    spend = sum(float(p.get("actual_spend") or 0) for p in projects)
    r1 = st.columns(4)
    ui.kpi(r1[0], "Total projects", len(df), "", ui.INDIGO)
    ui.kpi(r1[1], "Ongoing", cnt.get("Ongoing", 0), "", ui.TEAL)
    ui.kpi(r1[2], "Completed", cnt.get("Completed", 0), "", ui.TEAL)
    ui.kpi(r1[3], "Not started", cnt.get("Not Started", 0), "", ui.INDIGO)
    r2 = st.columns(4)
    ui.kpi(r2[0], "Delayed", len(delayed), f"more than {DELAYED_PP:.0f} pts behind plan", ui.RED)
    ui.kpi(r2[1], "Approved budget", f"{budget:,.0f}", "entered in repository", ui.ORANGE)
    ui.kpi(r2[2], "Actual spend", f"{spend:,.0f}", "entered in repository", ui.ORANGE)
    ui.kpi(r2[3], "Open risks", int(sum(open_risks.values())), "", ui.RED)
    c1, c2 = st.columns([2, 1])
    with c1:
        ui.section("Projects")
        cfgc = {"Progress %": st.column_config.ProgressColumn("Progress %", min_value=0, max_value=100, format="%.1f"),
                "Planned %": st.column_config.NumberColumn("Planned %", format="%.1f"),
                "Variance (pts)": st.column_config.NumberColumn("Variance (pts)", format="%+.1f"),
                "Forecast slip (d)": st.column_config.NumberColumn("Forecast slip (d)", format="%d")}
        stretch(st.dataframe, df, hide_index=True, column_config=cfgc, key="pf_table")
        st.caption("Drill down: choose the project in the sidebar, then open Project Dashboard.")
        st.download_button("Download portfolio table (CSV)", df.to_csv(index=False), file_name="portfolio.csv", mime="text/csv")
    with c2:
        show_chart(charts.donut(cnt, "Status mix", {"Ongoing": charts.TEAL, "Completed": charts.GREEN, "Not Started": charts.INDIGO, "On Hold": charts.AMBER, "Cancelled": charts.GREY}), "pf_donut")
    if len(delayed):
        st.markdown(f"**Management intervention:** {', '.join(delayed['Project'])}")
    else:
        st.caption("No project is more than 5 points behind plan.")


def page_repository():
    ui.page_title("Project Repository", "One permanent record per project, updated by each upload")
    if not projects:
        st.info("No projects yet. Upload a schedule file in the sidebar, or click **Load demo**.")
        return
    rows = []
    for p in projects:
        snaps = by_proj.get(p["project_id"], [])
        miss = sum(1 for f in ["category", "owner", "department", "manager", "budget", "scope"] if p.get(f) in (None, ""))
        rows.append({"ID": p["project_id"], "Name": p["project_name"], "Category": p.get("category"), "Owner": p.get("owner"), "Dept": p.get("department"),
                     "PM": p.get("manager"), "Source": (snaps[0].get("source_type") or "").replace(" (demo)", "").replace(" XER", "").replace(" XML", "") if snaps else "",
                     "Snapshots": len(snaps), "Missing fields": miss})
    df = pd.DataFrame(rows)
    stretch(st.dataframe, df, hide_index=True, key="repo_table")
    st.caption("Re-uploading a file with the same project name updates the record and adds a snapshot. History is never overwritten. Blank fields are shown as missing, never guessed.")
    st.download_button("Download CSV (opens in Excel)", df.to_csv(index=False), file_name="project_repository.csv", mime="text/csv")
    missing = [s for s in all_snaps if s.get("summary") is None]
    if missing:
        st.warning(f"{len(missing)} snapshot(s) were uploaded before summaries were stored, so the portfolio shows n/a for them.")
        if st.button("Calculate missing summaries", key="btn_calc_summ"):
            with st.spinner("Calculating..."):
                try:
                    done = importer.refresh_summaries()
                    st.session_state["flash"] = f"Calculated {done} summary(ies)."
                    ok = True
                except Exception as ex:
                    st.error(f"Could not calculate: {ex}")
                    ok = False
            if ok:
                st.rerun()
    ui.section("Delete a project")
    st.caption("Deletes the project with all its schedule snapshots, risks, lessons and saved AI results. This cannot be undone.")
    del_pid = st.selectbox("Project to delete", pids, format_func=lambda x: f"{x} · {name_of(x)}", key="del_pid")
    typed = st.text_input(f"Type the project ID ({del_pid}) to confirm", key=f"del_confirm_{del_pid}")
    if st.button("Delete project", key="btn_del_project", disabled=typed.strip() != del_pid):
        ok = False
        with st.spinner("Deleting..."):
            try:
                delete_project(del_pid)
                st.cache_data.clear()
                st.session_state["flash"] = f"Deleted project {del_pid}."
                ok = True
            except Exception as ex:
                st.error(f"Could not delete the project: {ex}")
        if ok:
            st.rerun()


def page_project_dashboard():
    if not active:
        ui.page_title("Project Dashboard", "")
        st.info("No project selected. Upload a schedule in the sidebar or click **Load demo**.")
        return
    p = pmap[active]
    snaps = by_proj.get(active, [])
    ui.page_title("Project Dashboard", f"{active} · {p['project_name']}")
    if not snaps:
        st.info("This project has no schedule yet. Upload a P6 or MS Project file in the sidebar.")
    else:
        latest = snaps[0]
        acts, e = get_prepared(latest["upload_id"], active, latest["data_date"])
        summ = latest.get("summary")
        if summ is None:
            summ = snapshot_summary(acts, latest["data_date"])
            meta = dict(latest.get("meta") or {})
            meta["summary"] = summ
            try:
                update_upload_meta(latest["upload_id"], meta)
            except Exception:
                pass
        r1 = st.columns(3)
        ui.kpi(r1[0], "Weighted progress", n(summ.get("actual"), 1, "%"), "by activity duration", ui.INDIGO)
        ui.kpi(r1[1], "Planned", n(summ.get("planned"), 1, "%"), f"data date {latest['data_date']}", ui.TEAL)
        ui.kpi(r1[2], "Variance", n(summ.get("variance"), 1), "percentage points", ui.RED)
        r2 = st.columns(3)
        ui.kpi(r2[0], "Late activities", summ.get("late", 0), "incomplete, finish date passed", ui.ORANGE)
        ui.kpi(r2[1], "Critical (float <= 0)", summ.get("critical_open", 0), "incomplete", ui.RED)
        ui.kpi(r2[2], "Finish slip", "n/a" if summ.get("slip_days") is None else f"{summ['slip_days']:+d} d", "source forecast vs baseline", ui.INDIGO)
        left, right = st.columns([3, 2])
        with left:
            show_chart(charts.fig_scurve(e, latest["data_date"], "S-curve"), "pd_scurve")
            ui.note("CALCULATED", "Planned = linear baseline progress weighted by duration. The actual line before the data date is estimated from actual start and finish dates.")
        with right:
            hist = pd.DataFrame([{"Data date": s["data_date"], "File": s["filename"], "Actual %": (s.get("summary") or {}).get("actual"),
                                  "Planned %": (s.get("summary") or {}).get("planned"), "Late": (s.get("summary") or {}).get("late"),
                                  "Critical": (s.get("summary") or {}).get("critical_open"), "Forecast finish": (s.get("summary") or {}).get("forecast_finish")}
                                 for s in snaps]).sort_values("Data date")
            ui.section("Snapshot history")
            stretch(st.dataframe, hist, hide_index=True, key="pd_hist")
            show_chart(charts.fig_snapshots(hist if len(hist) > 1 else None), "pd_snap_chart")
            ui.note("SOURCE", f"Baseline finish {summ.get('baseline_finish') or 'n/a'}, source forecast finish {summ.get('forecast_finish') or 'n/a'}. No independent forecast is generated.")
    # ---- project record
    ui.section("Project record")
    with st.form(f"rec_{active}"):
        c1, c2, c3 = st.columns(3)
        f_name = c1.text_input("Name", value=p.get("project_name") or "")
        f_cat = c2.text_input("Category", value=p.get("category") or "")
        f_owner = c3.text_input("Owner", value=p.get("owner") or "")
        c4, c5, c6 = st.columns(3)
        f_dept = c4.text_input("Department", value=p.get("department") or "")
        f_mgr = c5.text_input("Project manager", value=p.get("manager") or "")
        f_stage = c6.selectbox("Lifecycle stage", STAGE_LIST, index=STAGE_LIST.index(p["stage"]) if p.get("stage") in STAGE_LIST else 0)
        c7, c8, c9 = st.columns(3)
        ov_opts = ["(automatic)"] + STATUS_LIST
        f_over = c7.selectbox("Status override", ov_opts, index=ov_opts.index(p["status_override"]) if p.get("status_override") in ov_opts else 0,
                              help="Leave on automatic to use the status worked out from the latest schedule.")
        f_budget = c8.number_input("Approved budget", min_value=0.0, step=1000.0, value=float(p.get("budget") or 0.0))
        f_spend = c9.number_input("Actual expenditure", min_value=0.0, step=1000.0, value=float(p.get("actual_spend") or 0.0))
        f_scope = st.text_input("Scope", value=p.get("scope") or "")
        if st.form_submit_button("Save record", type="primary"):
            if not f_name.strip():
                st.error("Project name is required.")
            else:
                try:
                    save_project(active, f_name.strip(), f_cat, f_owner, f_dept, f_mgr, "", f_stage, f_budget or None, f_scope,
                                 actual_spend=f_spend or None, status_override=None if f_over == "(automatic)" else f_over)
                    st.session_state["flash"] = "Project record saved."
                    st.rerun()
                except Exception as ex:
                    if "rerun" in type(ex).__name__.lower():
                        raise
                    st.error(f"Could not save the record: {ex}")
    # ---- delete data
    with st.expander("Delete data"):
        st.caption("Remove one schedule snapshot, or the whole project. This cannot be undone.")
        if snaps:
            labels = {f"{s['data_date']} · {s['filename']} (upload {s['upload_id']})": s["upload_id"] for s in snaps}
            pick = st.selectbox("Snapshot", list(labels), key="del_snap_pick")
            sure = st.checkbox("Yes, delete this snapshot", key="del_snap_ok")
            if st.button("Delete snapshot", key="btn_del_snap", disabled=not sure):
                ok = False
                with st.spinner("Deleting..."):
                    try:
                        delete_upload(labels[pick])
                        st.cache_data.clear()
                        st.session_state["flash"] = "Snapshot deleted."
                        ok = True
                    except Exception as ex:
                        st.error(f"Could not delete the snapshot: {ex}")
                if ok:
                    st.rerun()
        st.markdown(f"**Delete the whole project ({active})**")
        typed = st.text_input(f"Type the project ID ({active}) to confirm", key=f"pd_del_confirm_{active}")
        if st.button("Delete project", key="btn_pd_del_project", disabled=typed.strip() != active):
            ok = False
            with st.spinner("Deleting..."):
                try:
                    delete_project(active)
                    st.cache_data.clear()
                    st.session_state["flash"] = f"Deleted project {active}."
                    ok = True
                except Exception as ex:
                    st.error(f"Could not delete the project: {ex}")
            if ok:
                st.rerun()


def page_compare():
    ui.page_title("Compare", "Compare projects side by side, or two schedule versions of one project")
    if not projects:
        st.info("No projects yet.")
        return
    t1, t2 = st.tabs(["Projects", "Schedule versions"])
    with t1:
        sel = st.multiselect("Projects", pids, default=pids[:2], format_func=name_of, key="cmp_projects")
        if sel:
            rows = {}
            bars = []
            for pid_ in sel:
                p = pmap[pid_]
                s = summary_of(pid_) or {}
                rows[p["project_name"]] = {"Status": status_of(p), "Progress %": n(s.get("actual")), "Planned %": n(s.get("planned")), "Variance (pts)": n(s.get("variance")),
                                           "Forecast slip (d)": "n/a" if s.get("slip_days") is None else str(s["slip_days"]), "Open risks": str(open_risks.get(pid_, 0)),
                                           "Budget": f"{float(p.get('budget') or 0):,.1f}", "Actual cost": f"{float(p.get('actual_spend') or 0):,.1f}"}
                bars.append({"Project": p["project_name"], "Actual %": s.get("actual") or 0, "Planned %": s.get("planned") or 0})
            show_chart(charts.planned_actual_bars(pd.DataFrame(bars), "Project", "Progress and planned by project", "Planned %", "Actual %"), "cmp_bars")
            stretch(st.dataframe, pd.DataFrame(rows), key="cmp_table")
        else:
            st.info("Choose one or more projects.")
    with t2:
        pid_v = st.selectbox("Project", pids, index=pids.index(active) if active in pids else 0, format_func=name_of, key="cmp_vproj")
        sn = by_proj.get(pid_v, [])
        if len(sn) < 2:
            st.info("This project needs at least two schedule snapshots. Upload another update with a different data date.")
        else:
            labels = {f"{s['data_date']} · {s['filename']} (upload {s['upload_id']})": s for s in sn}
            names = list(labels)
            c1, c2 = st.columns(2)
            old_pick = c1.selectbox("Older update", names, index=min(1, len(names) - 1), key="cmp_old")
            new_pick = c2.selectbox("Newer update", names, index=0, key="cmp_new")
            ck = f"cmp_res_{pid_v}"
            if old_pick == new_pick:
                st.warning("Choose two different snapshots.")
            elif st.button("Compare these snapshots", type="primary", key="btn_cmp_versions"):
                with st.spinner("Comparing..."):
                    try:
                        uo, un = labels[old_pick], labels[new_pick]
                        st.session_state[ck] = (old_pick, new_pick, *compare_uploads(load_activities(pid_v, uo["upload_id"]), uo["data_date"],
                                                                                    load_activities(pid_v, un["upload_id"]), un["data_date"]))
                    except Exception as ex:
                        st.error(f"Comparison failed: {ex}")
            res = st.session_state.get(ck)
            if res and res[0] == old_pick and res[1] == new_pick:
                stretch(st.dataframe, res[2], hide_index=True, key="cmp_meas")
                for note_ in res[4]:
                    st.caption(note_)
                ui.section("Activities that changed (biggest finish-date moves first, up to 50)")
                if res[3].empty:
                    st.info("No activity changes between these two snapshots.")
                else:
                    stretch(st.dataframe, res[3], hide_index=True, key="cmp_movers")


def page_progress():
    ui.page_title("Progress Monitoring", "Weighted progress, WBS analysis, delayed and critical activities")
    if not active:
        st.info("No project selected. Upload a schedule in the sidebar or click **Load demo**.")
        return
    snaps = by_proj.get(active, [])
    if not snaps:
        st.info("This project has no schedule yet. Upload a P6 or MS Project file in the sidebar.")
        return
    labels = {f"{s['data_date']} · {s['filename']}": s for s in snaps}
    snap = labels[st.selectbox("Schedule snapshot", list(labels), key=f"pm_snap_{active}")] if len(labels) > 1 else snaps[0]
    uid, dd = snap["upload_id"], snap["data_date"]
    sfx = f"{active}_{uid}"
    with st.expander("Calculation settings"):
        s1, s2, s3, s4 = st.columns(4)
        tol = s1.number_input("On-track tolerance (+/- pp)", 0.0, 20.0, 1.0, 0.5)
        behind = s2.number_input("'Behind' threshold (pp below plan)", 1.0, 50.0, 5.0, 0.5)
        crit = s3.number_input("Critical if float <= (days)", -100.0, 100.0, 0.0, 1.0)
        near = s4.number_input("Near-critical if float <= (days)", 0.0, 200.0, 10.0, 1.0)
    cfg = Cfg(tol, behind, crit, near)
    acts_all, e_all = get_prepared(uid, active, dd, tol, behind, crit, near)
    if e_all.empty:
        st.warning("This snapshot has no activities.")
        return

    # ---- filters
    f1, f2 = st.columns(2)
    sel_wbs = f1.multiselect("WBS", sorted(e_all["wbs_top"].unique()), key=f"f_wbs_{sfx}")
    sel_status = f2.multiselect("Status", analysis.STATUS_ORDER, key=f"f_status_{sfx}")
    code_cols = [c for c in e_all.columns if c.startswith("code__")]
    res_tbl = analysis.resource_table(e_all)
    with st.expander("More filters"):
        g1, g2, g3, g4 = st.columns(4)
        sub_pool = e_all[e_all["wbs_top"].isin(sel_wbs)] if sel_wbs else e_all
        sel_sub = g1.multiselect("Sub-WBS", sorted(sub_pool["wbs_sub"].unique()), key=f"f_sub_{sfx}")
        code_type, code_vals = None, []
        if code_cols:
            ct = g2.selectbox("Activity code type", ["(all)"] + [c[6:] for c in code_cols], key=f"f_ct_{sfx}")
            if ct != "(all)":
                code_type = "code__" + ct
                code_vals = g3.multiselect("Code values", sorted(e_all[code_type].dropna().unique()), key=f"f_cv_{sfx}")
        sel_res = g4.multiselect("Resource", sorted(res_tbl["Resource"].unique()) if not res_tbl.empty else [], key=f"f_res_{sfx}")
        only_delayed = st.checkbox("Delayed activities only", key=f"f_delayed_{sfx}")
    e = e_all
    if sel_wbs:
        e = e[e["wbs_top"].isin(sel_wbs)]
    if sel_status:
        e = e[e["status_calc"].isin(sel_status)]
    if sel_sub:
        e = e[e["wbs_sub"].isin(sel_sub)]
    if code_type and code_vals:
        e = e[e[code_type].isin(code_vals)]
    for rname in sel_res:
        e = e[e["res_json"].fillna("").str.contains(f'"r": {json.dumps(rname)}', regex=False)]
    if only_delayed:
        e = e[e["delayed"]]
    if e.empty:
        st.warning("No activities match these filters. Filters are combined (AND). Clear one to widen the selection.")
        return
    if len(e) != len(e_all):
        st.caption(f"Filtered: {len(e):,} of {len(e_all):,} activities")
    m = project_metrics(e, dd)
    ac, pl, var = m["actual_progress"], m["planned_progress"], m["progress_variance"]
    spi = ac / pl if (ac is not None and pl) else None
    status_label = analysis.rag(ac if ac is not None else np.nan, var if var is not None else np.nan, cfg)
    T = len(e)

    tabs = st.tabs(["Executive Summary", "Progress Analysis", "WBS & Codes", "Resources", "Schedule Performance", "Monthly Progress",
                    "Data Validation", "Excel Reports", "AI Insights", "Methodology"])

    # ------------------------------------------------------------ executive summary
    with tabs[0]:
        done, inprog, notst = int((e["status_calc"] == "Completed").sum()), int((e["status_calc"] == "In Progress").sum()), int((e["status_calc"] == "Not Started").sum())
        ndel, ncrit, nnear = int(e["delayed"].sum()), int(e["critical"].sum()), int(e["near_critical"].sum())
        r1 = st.columns(6)
        ui.kpi(r1[0], "Total activities", f"{T:,}", f"{e['wbs_top'].nunique()} WBS", ui.INDIGO)
        ui.kpi(r1[1], "Completed", f"{done:,}", f"{100 * done / T:.1f}% of activities", ui.GREEN)
        ui.kpi(r1[2], "In progress", f"{inprog:,}", f"{100 * inprog / T:.1f}% of activities", ui.TEAL)
        ui.kpi(r1[3], "Not started", f"{notst:,}", f"{100 * notst / T:.1f}% of activities", "#9CA3AF")
        ui.kpi(r1[4], "Delayed", f"{ndel:,}", f"{100 * ndel / T:.0f}% of activities", ui.ORANGE)
        ui.kpi(r1[5], "Critical (open)", f"{ncrit:,}", f"+{nnear:,} near-critical", ui.RED)
        r2 = st.columns(4)
        ui.kpi(r2[0], "Weighted actual", n(ac, 1, "%"), "progress by duration weight", ui.TEAL)
        ui.kpi(r2[1], "Weighted planned", n(pl, 1, "%"), f"at data date {dd}", ui.INDIGO)
        ui.kpi(r2[2], "Variance", n(var, 1, " pp"), "actual minus planned", ui.RED if (var is not None and var < -cfg.tol) else ui.GREEN)
        ui.kpi(r2[3], "SPI / status", f"{n(spi, 2)} · {status_label}", "actual / planned", ui.INDIGO)
        show_chart(charts.fig_scurve(e, dd, "S-curve: planned, actual and forecast"), "pm_scurve")
        c1, c2 = st.columns(2)
        with c1:
            show_chart(charts.fig_gauge(ac, pl), "pm_gauge")
        with c2:
            show_chart(charts.fig_status(e), "pm_status")
        wb = analysis.rollup(e, "wbs_top", "WBS", cfg)
        c3, c4 = st.columns(2)
        with c3:
            show_chart(charts.planned_actual_bars(wb, "WBS", "WBS-wise planned vs actual progress"), "pm_wbs")
        with c4:
            cr = analysis.code_rollups(e, cfg)
            if not cr.empty:
                first = cr["Code Type"].iloc[0]
                show_chart(charts.planned_actual_bars(cr[cr["Code Type"] == first], "Code Value", f"{first}-wise planned vs actual"), "pm_code")
            else:
                show_chart(charts.fig_late(e, dd), "pm_late_exec")
        ui.section("Key messages")
        ui.note("CALCULATED", "Computed directly from the schedule data. No AI is involved.")
        msgs = [f"Weighted progress is **{n(ac, 1, '%')}** against **{n(pl, 1, '%')}** planned (**{n(var, 1, ' pp')}**, SPI {n(spi, 2)}). Status: **{status_label}**."]
        if not wb.empty and wb["Variance (pp)"].notna().any():
            w_ = wb.sort_values("Variance (pp)").iloc[0]
            msgs.append(f"Largest negative WBS variance: **{w_['WBS']}** at {n(w_['Variance (pp)'], 1, ' pp')} ({n(w_['Actual %'], 1, '%')} vs {n(w_['Planned %'], 1, '%')} planned).")
        negf = int(((e["total_float_days"] < 0) & (e["actual_pct"].fillna(0) < 100)).sum())
        msgs.append(f"**{ncrit:,}** open critical activities (float <= {cfg.crit_float:g} d), **{negf:,}** with negative float, and **{nnear:,}** near-critical.")
        msgs.append(f"**{ndel:,}** activities are delayed (behind plan, past their finish date, late to start, or finishing after baseline).")
        unk = int(((e["actual_pct"].fillna(0) < 100) & e["total_float_days"].isna()).sum())
        if unk:
            msgs.append(f"{unk:,} open activities have no total float in the file, so their criticality is unknown.")
        for t_ in msgs:
            st.markdown(f"- {t_}")

    # ------------------------------------------------------------ progress analysis
    with tabs[1]:
        ui.section("Overall project progress")
        c1, c2 = st.columns(2)
        with c1:
            stretch(st.dataframe, analysis.overall_table(e, dd, cfg), hide_index=True, key="pa_overall")
        with c2:
            show_chart(charts.fig_scurve(e, dd, "S-curve"), "pa_scurve")
        ui.section("Activity status summary")
        show_table(analysis.status_summary(e), "pa_status")
        ui.section("How actual progress was derived")
        show_table(analysis.basis_table(e), "pa_basis")
        ui.section("Planned vs actual variance, all activities")
        q = st.text_input("Search activity ID or name", key="pa_search")
        vt = analysis.activity_table(e)[["Activity ID", "Activity Name", "WBS", "Status", "Planned %", "Actual %", "Variance (pp)", "Baseline Finish", "Forecast Finish", "Finish Slip (d)"]]
        if q:
            vt = vt[vt["Activity ID"].astype(str).str.contains(q, case=False, na=False) | vt["Activity Name"].astype(str).str.contains(q, case=False, na=False)]
        show_table(vt, "pa_variance", height=460)

    # ------------------------------------------------------------ WBS and codes
    with tabs[2]:
        ui.section("WBS-wise progress")
        show_table(wb, "wc_wbs")
        sw = analysis.rollup(e, "wbs_sub", "Sub-WBS", cfg)
        if len(sw) > len(wb):
            ui.section("Sub-WBS progress")
            show_table(sw, "wc_sub")
            show_chart(charts.planned_actual_bars(sw, "Sub-WBS", "Sub-WBS planned vs actual"), "wc_subchart")
        ui.section("Activity code-wise progress")
        cr = analysis.code_rollups(e, cfg)
        if cr.empty:
            st.info("This snapshot has no activity codes. XER files carry them in the ACTVTYPE, ACTVCODE and TASKACTV tables.")
        else:
            ctype = st.selectbox("Code type", sorted(cr["Code Type"].unique()), key="wc_ctype")
            sub = cr[cr["Code Type"] == ctype]
            show_table(sub, "wc_codes")
            show_chart(charts.planned_actual_bars(sub, "Code Value", f"{ctype}: planned vs actual"), "wc_codechart")

    # ------------------------------------------------------------ resources
    with tabs[3]:
        ui.section("Resource-wise analysis")
        rr = analysis.resource_table(e)
        if rr.empty:
            st.info("No resource assignments in this snapshot. XER files carry them in the RSRC and TASKRSRC tables.")
        else:
            st.caption("Planned % and Actual % are weighted by each resource's budget units. Compare Actual % with Units Consumed % to spot over or under consumption relative to progress.")
            show_table(rr, "rs_table")
            c1, c2 = st.columns(2)
            with c1:
                show_chart(charts.fig_resources(rr), "rs_units")
            with c2:
                show_chart(charts.planned_actual_bars(rr.head(15), "Resource", "Resource progress: planned vs actual"), "rs_prog")

    # ------------------------------------------------------------ schedule performance
    with tabs[4]:
        m6 = st.columns(6)
        ui.kpi(m6[0], "Behind schedule", int(e["behind"].sum()), "", ui.ORANGE)
        ui.kpi(m6[1], "Late to start", int(e["late_start"].sum()), "", ui.ORANGE)
        ui.kpi(m6[2], "Past finish date", int(e["past_finish"].sum()), "", ui.RED)
        ui.kpi(m6[3], "Finish after baseline", int(e["late_finish"].sum()), "", ui.ORANGE)
        ui.kpi(m6[4], "Critical", ncrit, "", ui.RED)
        ui.kpi(m6[5], "Near-critical", nnear, "", ui.INDIGO)
        c1, c2 = st.columns(2)
        with c1:
            show_chart(charts.fig_late(e, dd), "sp_late")
        with c2:
            dw = e[e["delayed"]].groupby("wbs_top").size().reset_index(name="Delayed activities").sort_values("Delayed activities", ascending=False)
            show_chart(charts.fig_hbar(dw, "wbs_top", "Delayed activities", "Delayed activities by WBS", charts.AMBER), "sp_wbs")
        c3, c4 = st.columns(2)
        with c3:
            show_chart(charts.fig_float(e), "sp_float")
        with c4:
            cw = e[e["critical"]].groupby("wbs_top").size().reset_index(name="Critical activities").sort_values("Critical activities", ascending=False)
            show_chart(charts.fig_hbar(cw, "wbs_top", "Critical activities", "Critical activities by WBS", charts.RED), "sp_crit")
        t1, t2, t3, t4, t5 = st.tabs(["Delayed", "Behind schedule", "Late start", "Finish after baseline", "Critical & near-critical"])
        with t1:
            show_table(analysis.activity_table(e[e["delayed"]].sort_values("variance_pp")), "sp_t_delayed", 420)
        with t2:
            show_table(analysis.activity_table(e[e["behind"]].sort_values("variance_pp")), "sp_t_behind", 420)
        with t3:
            show_table(analysis.activity_table(e[e["late_start"]].sort_values("start_dt")), "sp_t_late_start", 420)
        with t4:
            show_table(analysis.activity_table(e[e["late_finish"]].sort_values("finish_slip_d", ascending=False)), "sp_t_late_fin", 420)
        with t5:
            show_table(analysis.activity_table(e[e["critical"] | e["near_critical"]].sort_values("total_float_days")), "sp_t_crit", 420)

    # ------------------------------------------------------------ monthly
    with tabs[5]:
        mt = analysis.monthly_table(e, dd)
        show_chart(charts.fig_monthly(mt), "mo_chart")
        show_table(mt, "mo_table")
        st.caption("Planned = weighted baseline progress per month. Actual = reconstructed from actual start and finish dates, up to the data date. Forecast runs from the data date.")

    # ------------------------------------------------------------ validation
    with tabs[6]:
        vt = analysis.validation_table(e_all, dd, snap.get("meta"))
        v = st.columns(3)
        ui.kpi(v[0], "High severity", int((vt["Severity"] == "High").sum()), "", ui.RED)
        ui.kpi(v[1], "Medium", int((vt["Severity"] == "Medium").sum()), "", ui.ORANGE)
        ui.kpi(v[2], "Data date", str(dd), "from the file or chosen at import", ui.INDIGO)
        if vt.empty:
            st.success("No data-quality issues were found by the automatic checks.")
        else:
            show_table(vt, "dv_table")
        st.caption("Validation covers the whole snapshot, not only the filtered selection. Nothing is changed or assumed; issues are only reported.")
        with st.expander("Fields found in this snapshot"):
            base = ["start", "finish", "actual_start", "actual_finish", "baseline_start", "baseline_finish", "original_duration", "duration_pct",
                    "physical_pct", "total_float_days", "wbs_l1", "res_json"] + code_cols
            av = pd.DataFrame([{"Field": c, "Filled": int(acts_all[c].notna().sum()) if c in acts_all else 0, "Of": len(acts_all)} for c in base])
            av["% filled"] = (av["Filled"] / av["Of"] * 100).round(0)
            stretch(st.dataframe, av, hide_index=True, key="dv_avail")

    # ------------------------------------------------------------ excel
    with tabs[7]:
        ui.section("Downloadable Excel report")
        st.write("One workbook with every table for the current filters, the data validation results and the methodology.")
        sig = hashlib.sha1(json.dumps([sfx, sel_wbs, sel_status, sel_sub, code_type, code_vals, sel_res, only_delayed, tol, behind, crit, near], default=str).encode()).hexdigest()
        if st.button("Prepare Excel workbook", type="primary", key="btn_xlsx"):
            with st.spinner("Building the workbook..."):
                tables = {"Overall": analysis.overall_table(e, dd, cfg), "Status Summary": analysis.status_summary(e), "WBS Progress": wb,
                          "Sub-WBS Progress": analysis.rollup(e, "wbs_sub", "Sub-WBS", cfg), "Code Progress": analysis.code_rollups(e, cfg),
                          "Resources": analysis.resource_table(e), "Variance": analysis.activity_table(e), "Delayed": analysis.activity_table(e[e["delayed"]]),
                          "Critical": analysis.activity_table(e[e["critical"] | e["near_critical"]]), "Monthly": analysis.monthly_table(e, dd), "Validation": vt}
                head = {"Project": name_of(active), "Snapshot": f"{dd} · {snap['filename']}", "Activities in report": f"{len(e):,} of {len(e_all):,}",
                        "Generated": pd.Timestamp.now().strftime("%d-%b-%Y %H:%M")}
                st.session_state["xlsx"] = (sig, analysis.build_workbook(tables, head))
        cached = st.session_state.get("xlsx")
        if cached and cached[0] == sig:
            st.download_button("Download Excel report", cached[1], file_name=f"{active}_progress_{str(dd).replace('-', '')}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        elif cached:
            st.info("Filters or settings changed since the last build. Prepare the workbook again.")

    # ------------------------------------------------------------ AI insights
    with tabs[8]:
        st.caption("The AI receives only calculated numbers and short activity lists, never the file. Its text is advisory; check it against the tables.")
        project = pmap[active]
        m_full = full_metrics(e_all, dd)
        latest = {"upload_id": uid, "data_date": dd, "filename": snap["filename"]}
        ai_key = f"ai_summary_{active}_{uid}"
        ui.section("AI project summary")
        if ai_key not in st.session_state:
            try:
                sv = latest_ai_output(active, uid, "summary")
                if sv:
                    st.session_state[ai_key], st.session_state[ai_key + "_when"] = sv["content"], sv["created_at"]
            except Exception:
                pass
        if st.button("Generate AI summary", key="btn_ai_summary", type="primary"):
            with st.spinner("Reading the schedule..."):
                try:
                    st.session_state[ai_key] = summarize_schedule(project, latest, m_full, e_all)
                    st.session_state.pop(ai_key + "_when", None)
                    try:
                        save_ai_output(active, uid, "summary", st.session_state[ai_key])
                    except Exception:
                        st.caption("This summary was not saved. Run supabase_v2.sql in Supabase to keep summaries.")
                except Exception as ex:
                    st.error(f"AI summary failed: {ex}")
        if st.session_state.get(ai_key):
            st.markdown(st.session_state[ai_key])
            if st.session_state.get(ai_key + "_when"):
                st.caption(f"Saved summary from {str(st.session_state[ai_key + '_when']).replace('T', ' ')} UTC. Click Generate AI summary for a fresh one.")
            st.caption("AI-generated from the uploaded schedule. Please check important points before sharing.")
        ui.section("Ask your schedule")
        st.caption("Examples: Which critical activities finish in the next 30 days? Which activities mention excavation? How many activities are late?")
        qa_key = f"qa_{active}_{uid}"
        with st.form("ask_form", clear_on_submit=True):
            question = st.text_input("Your question")
            asked = st.form_submit_button("Ask", type="primary")
        if asked and question.strip():
            with st.spinner("Searching the schedule..."):
                try:
                    st.session_state.setdefault(qa_key, []).insert(0, (question.strip(), ask_schedule(question.strip(), project, latest, m_full, e_all)))
                except Exception as ex:
                    st.error(f"Could not answer: {ex}")
        for q_text, a_text in st.session_state.get(qa_key, [])[:5]:
            st.markdown(f"**Q: {q_text}**")
            st.markdown(a_text)
        ui.section("One-page PDF report")
        st.caption("Click Generate AI summary first if you want the written summary in the PDF.")
        try:
            st.download_button("Download one-page PDF report", build_project_pdf(project, latest, m_full, e_all, st.session_state.get(ai_key)),
                               file_name=f"{active}_ProjectIQ_report.pdf", mime="application/pdf")
        except Exception as ex:
            st.warning(f"PDF report is not available: {ex}")
        ui.section("Schedule Agent")
        st.caption("The agent reviews this schedule on its own and drafts risks and lessons for your approval.")
        st.button("Open Schedule Agent", key="btn_open_agent", on_click=goto, args=("Schedule Agent",))

    # ------------------------------------------------------------ methodology
    with tabs[9]:
        ui.section("Calculation methodology")
        for topic, text in analysis.METHODOLOGY:
            st.markdown(f"**{topic}**: {text}")
        ui.section("Current settings")
        st.markdown(f"- On-track tolerance: +/- {tol:g} pp\n- Behind threshold: {behind:g} pp below plan\n- Critical: float <= {crit:g} d; near-critical: float <= {near:g} d")
        ui.section("Assumptions and limitations")
        for t_ in analysis.LIMITS:
            st.markdown(f"- {t_}")


def page_agent():
    ui.page_title("Schedule Agent", "An AI agent reviews the schedule, drafts risks and lessons, and you approve every record")
    if not active:
        st.info("No project selected. Upload a schedule in the sidebar or click **Load demo**.")
        return
    snaps = by_proj.get(active, [])
    if not snaps:
        st.info("This project has no schedule yet. Upload one in the sidebar, then come back here.")
        return
    latest, prev = snaps[0], (snaps[1] if len(snaps) > 1 else None)
    project = pmap[active]
    st.info("**What the Schedule Agent does.** It reviews the latest schedule by itself. It chooses which checks to run (late activities, critical path, negative float, "
            "upcoming finishes, comparison with the previous snapshot), writes a findings report, and drafts risk and lesson records. "
            "**It never saves anything on its own. You approve every record first.**")
    acts, e = get_prepared(latest["upload_id"], active, latest["data_date"])
    m = full_metrics(e, latest["data_date"])
    run_key = f"agent_run_{active}_{latest['upload_id']}"
    res = st.session_state.get(run_key)
    if res is None:
        try:
            sv = latest_ai_output(active, latest["upload_id"], "agent")
            if sv:
                res = json.loads(sv["content"])
                res["output_id"], res["saved_at"] = sv["output_id"], sv["created_at"]
                st.session_state[run_key] = res
        except Exception:
            res = None

    def persist_run(r):
        try:
            if r.get("output_id"):
                update_ai_output(r["output_id"], {k: r[k] for k in ("report", "trace", "drafts", "mode")})
        except Exception:
            pass

    drafts_now = res["drafts"] if res else []
    n_saved = sum(d["status"] == "saved" for d in drafts_now)
    n_pending = sum(d["status"] == "pending" for d in drafts_now)
    flow = [("1. Observe", "Schedule loaded", True), ("2. Analyse", "Agent runs checks", bool(res)), ("3. Report", "Findings written", bool(res)),
            ("4. Draft", f"{len(drafts_now)} records drafted", bool(res) and len(drafts_now) > 0),
            ("5. Approve", "You review", bool(res) and len(drafts_now) > 0 and n_pending == 0), ("6. Save", f"{n_saved} saved to registers", n_saved > 0)]
    for col, (nm, sub, done) in zip(st.columns(6), flow):
        col.markdown(f"**{'✅' if done else '⬜'} {nm}**  \n<span style='color:#6B7280;font-size:.78rem'>{sub}</span>", unsafe_allow_html=True)
    st.caption(f"Schedule: {latest['filename']} · data date {latest['data_date']} · "
               + (f"previous snapshot found (data date {prev['data_date']})" if prev else "no previous snapshot to compare"))

    if st.button("Run Schedule Agent", type="primary", key="btn_run_agent"):
        ctx = Ctx(project, latest, acts, e, m, prev=prev, loader=(lambda u, _p=active: load_activities(_p, u)))
        with st.status("Schedule Agent is working...", expanded=True) as status:
            def on_step(entry):
                icon = {"tool": "🔧", "draft": "📝", "info": "🧭"}.get(entry["kind"], "•")
                st.write(f"{icon} **{entry['title']}**  \n{entry['detail']}")
            try:
                new_run = run_agent(ctx, on_step=on_step)
                try:
                    new_run["output_id"] = save_ai_output(active, latest["upload_id"], "agent", {k: new_run[k] for k in ("report", "trace", "drafts", "mode")})
                except Exception:
                    st.caption("This run was not saved. Run supabase_v2.sql in Supabase to keep agent runs.")
                st.session_state[run_key] = new_run
                status.update(label="Agent finished", state="complete", expanded=False)
            except Exception as ex:
                status.update(label="Agent stopped", state="error")
                st.error(f"The agent could not finish: {ex}")
        res = st.session_state.get(run_key)

    if not res:
        return
    if res.get("saved_at"):
        st.info(f"Showing the saved agent run from {str(res['saved_at']).replace('T', ' ')} UTC. Click **Run Schedule Agent** for a fresh review.")
    if res["mode"] == "guided":
        st.caption("Guided mode: the model could not format tool calls this time, so the same checks ran in a fixed order.")
    with st.expander(f"Agent activity log ({len(res['trace'])} steps)", expanded=False):
        for entry in res["trace"]:
            icon = {"tool": "🔧", "draft": "📝", "info": "🧭"}.get(entry["kind"], "•")
            st.markdown(f"{icon} **{entry['title']}**  \n{entry['detail']}")
    ui.section("Agent report")
    st.markdown(res["report"] or "The agent returned no report.")
    st.caption("AI-generated from the uploaded schedule. Check important points before sharing.")
    ui.section("Review and approve the drafted records")
    if not res["drafts"]:
        st.info("The agent did not find evidence strong enough to draft a risk or a lesson.")
    for i, dft in enumerate(res["drafts"]):
        with st.container(border=True):
            k = f"{run_key}_{i}"
            if dft["type"] == "risk":
                st.markdown(f"**Draft {dft['kind'].lower()}** · {dft['impact']} impact · {dft['probability']} probability")
                if dft["status"] == "pending":
                    t_in = st.text_input("Title", value=dft["title"], key=f"t_{k}")
                    d_in = st.text_area("Description", value=dft["description"], key=f"d_{k}")
                    m_in = st.text_area("Mitigation / corrective action", value=dft["mitigation"], key=f"m_{k}")
                    b1, b2 = st.columns(2)
                    if b1.button("Approve and save to Risk & Issues", key=f"ap_{k}", type="primary"):
                        add_risk(active, t_in, d_in + f"\n\nSource: ProjectIQ Schedule Agent, schedule data date {latest['data_date']}. Approved by a user.",
                                 dft["kind"], dft["impact"], dft["probability"], "To be assigned", m_in, str(date.today() + timedelta(days=30)), "Open")
                        dft["status"] = "saved"
                        persist_run(res)
                        st.rerun()
                    if b2.button("Reject", key=f"rj_{k}"):
                        dft["status"] = "rejected"
                        persist_run(res)
                        st.rerun()
                else:
                    st.write(dft["title"])
            else:
                st.markdown(f"**Draft lesson** · {dft['category']}")
                if dft["status"] == "pending":
                    i_in = st.text_area("Issue / lesson", value=dft["issue"], key=f"i_{k}")
                    im_in = st.text_area("Impact", value=dft["impact"], key=f"im_{k}")
                    r_in = st.text_area("Recommendation for future projects", value=dft["recommendation"], key=f"r_{k}")
                    b1, b2 = st.columns(2)
                    if b1.button("Approve and save to Lessons Learned", key=f"ap_{k}", type="primary"):
                        add_lesson(active, dft["category"], i_in, "", im_in, "", r_in,
                                   f"ProjectIQ Schedule Agent review, schedule data date {latest['data_date']}. Approved by a user.")
                        dft["status"] = "saved"
                        persist_run(res)
                        st.rerun()
                    if b2.button("Reject", key=f"rj_{k}"):
                        dft["status"] = "rejected"
                        persist_run(res)
                        st.rerun()
                else:
                    st.write(dft["issue"])
            if dft["status"] == "saved":
                st.success("Approved and saved to the register.")
            elif dft["status"] == "rejected":
                st.caption("Rejected. Nothing was saved.")


def page_risks():
    ui.page_title("Risk & Issues", "Register of risks and issues, linked to projects")
    if not projects:
        st.info("Register a project before adding risks or issues.")
        return
    with st.expander("Register a risk or issue", expanded=not risks_all):
        with st.form("risk_form", clear_on_submit=True):
            proj = st.selectbox("Project", pids, index=pids.index(active) if active in pids else 0, format_func=name_of)
            title = st.text_input("Risk / issue title *")
            description = st.text_area("Description")
            c1, c2, c3 = st.columns(3)
            kind = c1.selectbox("Type", ["Risk", "Issue"])
            impact = c2.selectbox("Impact", ["Low", "Medium", "High", "Critical"])
            probability = c3.selectbox("Probability", ["Low", "Medium", "High", "Not assessed"])
            c4, c5, c6 = st.columns(3)
            owner = c4.text_input("Owner")
            due = c5.date_input("Target resolution date")
            status = c6.selectbox("Status", ["Open", "In Progress", "Mitigated", "Closed"])
            mitigation = st.text_area("Mitigation / corrective action")
            if st.form_submit_button("Save register item", type="primary"):
                if not title.strip():
                    st.error("A title is required.")
                else:
                    add_risk(proj, title, description, kind, impact, probability, owner, mitigation, str(due), status)
                    st.session_state["flash"] = "Register item saved."
                    st.rerun()
    ui.section("Risk & issue register")
    if risks_all:
        stretch(st.dataframe, pd.DataFrame(risks_all), hide_index=True, key="risk_table")
    else:
        st.info("No risks or issues have been recorded. The platform will not invent them from missing data.")


def page_lessons():
    ui.page_title("Lessons Learned", "Organisational lessons, traceable to the originating project")
    if not projects:
        st.info("Register a project before recording a lesson.")
        return
    cats = ["Engineering & Technical", "Planning & Scheduling", "Procurement & Long-Lead Items", "Contractor & Consultant", "Scope & Cost",
            "Construction & Commissioning", "Handover", "Contractual & Stakeholder"]
    lessons = list_lessons()
    with st.expander("Capture a lesson", expanded=not lessons):
        with st.form("lesson_form", clear_on_submit=True):
            proj = st.selectbox("Originating project", pids, index=pids.index(active) if active in pids else 0, format_func=name_of)
            category = st.selectbox("Category", cats)
            issue = st.text_area("Observed issue / lesson *")
            cause = st.text_area("Root cause (only if established)")
            impact = st.text_area("Impact / consequence")
            action = st.text_area("Corrective action taken")
            recommendation = st.text_area("Recommendation for future projects")
            evidence = st.text_input("Evidence / source document reference")
            if st.form_submit_button("Save lesson", type="primary"):
                if not issue.strip():
                    st.error("Describe the issue or lesson.")
                else:
                    add_lesson(proj, category, issue, cause, impact, action, recommendation, evidence)
                    st.session_state["flash"] = "Lesson saved with originating project traceability."
                    st.rerun()
    ui.section("Lessons database")
    if lessons:
        stretch(st.dataframe, pd.DataFrame(lessons), hide_index=True, key="lesson_table")
        st.caption("Recurring-issue classification is intentionally not automated. Similarity and frequency need evidence review before a lesson is labelled recurring.")
    else:
        st.info("No lessons have been recorded yet.")


{"Portfolio Dashboard": page_portfolio, "Project Repository": page_repository, "Project Dashboard": page_project_dashboard, "Compare": page_compare,
 "Progress Monitoring": page_progress, "Schedule Agent": page_agent, "Risk & Issues": page_risks, "Lessons Learned": page_lessons}[page]()
