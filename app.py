"""P6 Progress Dashboard.  Run:  streamlit run app.py"""
import hashlib
import hmac
import io
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import ai, db, metrics, parsers, ui

st.set_page_config(page_title="P6 Progress Dashboard", page_icon="📊", layout="wide")
ui.inject_css()

# ------------------------------------------------------------------ optional password
_pw = ui.secret("APP_PASSWORD")
if _pw and not st.session_state.get("authed"):
    st.title("📊 P6 Progress Dashboard")
    typed = st.text_input("Password", type="password")
    if typed and hmac.compare_digest(typed, str(_pw)):
        st.session_state["authed"] = True
        st.rerun()
    elif typed:
        st.error("Wrong password.")
    st.stop()


# ------------------------------------------------------------------ database + cached readers
@st.cache_resource(show_spinner=False)
def get_eng():
    return db.get_engine(ui.secret("DATABASE_URL"))


try:
    eng, db_error = get_eng(), None
except Exception as ex:  # bad URL, no network ...
    eng, db_error = None, str(ex)


@st.cache_data(show_spinner="Reading file…")
def read_file(name, raw, proj_id, unit, frac):
    return parsers.load_file(name, raw, proj_id, unit, frac)


@st.cache_data(show_spinner=False)
def xer_projects(raw):
    return parsers.list_xer_projects(raw)


@st.cache_data(ttl=300, show_spinner=False)
def q_projects(_e):
    return db.list_projects(_e)


@st.cache_data(ttl=300, show_spinner=False)
def q_snapshots(_e, project):
    return db.list_snapshots(_e, project)


@st.cache_data(ttl=300, show_spinner=False)
def q_portfolio(_e):
    return db.portfolio(_e)


@st.cache_data(ttl=300, show_spinner=False)
def q_activities(_e, sid):
    snaps = pd.read_sql(db.text("SELECT * FROM snapshots WHERE snapshot_id=:i"), _e, params={"i": int(sid)})
    row = snaps.iloc[0] if len(snaps) else None
    return parsers.add_flags(db.load_activities(_e, sid, row))


@st.cache_data(ttl=300, show_spinner=False)
def q_act_hist(_e, project, aid):
    return db.activity_history(_e, project, aid)


# ------------------------------------------------------------------ sidebar: choose data
df, meta, project, fh = None, {}, "", None
with st.sidebar:
    st.markdown("### 📊 P6 Progress")
    modes = ["Upload file"] + (["Saved snapshot"] if eng else [])
    mode = st.radio("Data source", modes, horizontal=True, label_visibility="collapsed")

    if mode == "Upload file":
        up = st.file_uploader("P6 export", type=["xlsx", "xls", "csv", "xer", "xml"])
        with st.expander("Import options"):
            unit = st.selectbox("Durations in file are", ["auto", "days", "hours"])
            frac = st.selectbox("% values are fractions (0–1)?", ["auto", "yes", "no"])
        if up:
            raw, proj_id = up.getvalue(), None
            fh = hashlib.sha256(raw).hexdigest()
            try:
                if up.name.lower().endswith(".xer"):
                    pr = xer_projects(raw)
                    if len(pr) > 1:
                        names = dict(zip(pr["proj_id"], pr["name"] + " (" + pr["tasks"].astype(str) + " activities)"))
                        proj_id = st.selectbox("Project inside this XER", list(names), format_func=names.get)
                df, meta = read_file(up.name, raw, proj_id, unit, frac)
                df = df.copy()
            except Exception as ex:
                st.error(f"Could not read this file: {ex}")
        if df is not None:
            project = st.text_input("Project name", value=meta.get("project_name") or Path(up.name).stem,
                                    key=f"pn_{fh}").strip()
            dd = st.date_input("Data date", value=pd.Timestamp(meta["data_date"]).date(), key=f"dd_{fh}")
            df["planned_pct"] = metrics.planned_pct(df, dd)
            if eng and project:
                sid_existing = db.snapshot_id(eng, project, dd)
                label = st.text_input("Baseline label (optional)", key=f"bl_{fh}", placeholder="e.g. BL2 – Mar 2026")
                if st.button("Replace saved snapshot" if sid_existing else "💾 Save to history", type="primary"):
                    try:
                        db.save_snapshot(eng, project, dd, df, metrics.headline(df), fh, label or None,
                                         replace=bool(sid_existing))
                        st.cache_data.clear()
                        st.success("Saved to history.")
                    except Exception as ex:
                        st.error(f"Save failed: {ex}")
    else:
        projects = q_projects(eng)
        if not projects:
            st.info("No saved projects yet. Upload a file and press Save.")
        else:
            project = st.selectbox("Project", projects)
            snaps = q_snapshots(eng, project)
            ids = list(snaps["snapshot_id"][::-1])
            when = dict(zip(snaps["snapshot_id"], snaps["data_date"].dt.strftime("%d %b %Y")))
            sid = st.selectbox("Snapshot (data date)", ids, format_func=when.get)
            df = q_activities(eng, sid).copy()
            dd = snaps.loc[snaps["snapshot_id"] == sid, "data_date"].iloc[0].date()
            meta = {"project_name": project, "source": "Saved snapshot", "excluded_loe_wbs": 0}
            df["planned_pct"] = metrics.planned_pct(df, dd)
    if db_error:
        st.warning("History database unavailable – running without history.\n\n" + db_error[:200])
    elif eng:
        st.caption("History: " + ("Supabase / Postgres" if ui.secret("DATABASE_URL") else "local SQLite file"))

if df is None:
    st.title("📊 P6 Progress Dashboard")
    st.info("Upload a Primavera P6 export (Excel, CSV, XER or XML) in the sidebar to begin. "
            "Nothing is shown until real data is loaded, and nothing is made up.")
    st.stop()

# ------------------------------------------------------------------ filters
FILTERS = [("wbs", "WBS"), ("sub_wbs", "Sub-WBS"), ("activity_code", "Activity code"),
           ("discipline", "Discipline"), ("resource", "Resource"), ("status_bucket", "Status")]
f = df
with st.sidebar.expander("Filters"):
    for col, lab in FILTERS:
        if metrics.has(df, col):
            opts = sorted(df[col].dropna().astype(str).unique())
            sel = st.multiselect(lab, opts, key=f"flt_{col}_{abs(hash(tuple(opts)))}")
            if sel:
                f = f[f[col].astype(str).isin(sel)]
if f.empty:
    st.warning("The current filters match no activities. Clear a filter in the sidebar.")
    st.stop()

head = metrics.headline(f)
dd_ts = pd.Timestamp(dd)
history = q_snapshots(eng, project) if (eng and project) else pd.DataFrame()
prev_head = None
if len(history):
    p = history[history["data_date"] < dd_ts]
    if len(p):
        prev_head = {"actual": p["actual_pct"].iloc[-1]}

GROUPS = [("wbs", "WBS"), ("sub_wbs", "Sub-WBS"), ("activity_code", "Activity code"),
          ("discipline", "Discipline"), ("resource", "Resource")]

# ------------------------------------------------------------------ header + navigation
rag_text, rag_color = metrics.rag(head["variance"])
ui.header(project or "Project", rag_text, rag_color,
          f"Data date {dd_ts:%d %b %Y}  ·  Progress: {f['pct_metric'].iloc[0]}  ·  Weighted by: {f['weight_basis'].iloc[0]}")
PAGES = ["Overview", "Progress", "Schedule", "Cost & Resources", "History", "AI Assistant", "Data"]
if hasattr(st, "segmented_control"):
    page = st.segmented_control("Page", PAGES, default="Overview", key="page", label_visibility="collapsed")
else:
    page = st.radio("Page", PAGES, horizontal=True, key="page", label_visibility="collapsed")
page = page or "Overview"


# ------------------------------------------------------------------ pages
def page_overview():
    h = head
    ui.kpis([
        dict(label="Planned", value=ui.fmt_pct(h["planned"]), bar=h["planned"], color=ui.PLANNED, hero=True),
        dict(label="Actual", value=ui.fmt_pct(h["actual"]), bar=h["actual"], color=ui.ACTUAL, hero=True),
        dict(label="Variance", sub=rag_text, hero=True, tint=True, color=rag_color,
             value=f"{h['variance']:+.1f} pts" if h["variance"] == h["variance"] else "n/a"),
        dict(label="Forecast finish", value=ui.fmt_date(h["forecast_finish"]), hero=True,
             sub=(f"{h['slip_days']:+d} days vs baseline " + ui.fmt_date(h["baseline_finish"])) if h["slip_days"] is not None else None),
    ])
    ui.kpis([
        dict(label="Activities", value=f"{h['total']:,}"), dict(label="Completed", value=f"{h['completed']:,}"),
        dict(label="In progress", value=f"{h['in_progress']:,}"), dict(label="Not started", value=f"{h['not_started']:,}"),
        dict(label="Delayed (open)", value=f"{h['delayed']:,}"),
        dict(label="Critical (open)", value=f"{h['critical']:,}" if metrics.has(f, "total_float") else "n/a",
             sub=None if metrics.has(f, "total_float") else "Total Float not in file"),
    ])
    ui.note(metrics.narrative(h, prev_head))
    c1, c2 = st.columns([2, 1])
    with c1:
        st.markdown("**Top delayed activities**")
        cols = ["activity_id", "activity_name", "wbs", "finish_variance_days", "total_float", "actual_pct"]
        ui.table(f[f.delayed].sort_values("finish_variance_days", ascending=False).head(8), cols)
        st.markdown("**Top critical activities**")
        if metrics.has(f, "total_float"):
            ui.table(f[f.critical].sort_values("total_float").head(8), cols)
        else:
            st.caption("Total Float is not in the file.")
    with c2:
        cnt = f["status_bucket"].value_counts()
        fig = go.Figure(go.Pie(labels=cnt.index, values=cnt.values, hole=0.62, sort=False,
                               marker_colors=[ui.STATUS_COLORS.get(k, "#999") for k in cnt.index]))
        fig.add_annotation(text=f"<b>{h['completed'] / h['total'] * 100:.0f}%</b><br>complete", showarrow=False,
                           font=dict(size=18))
        fig.update_layout(showlegend=True, legend=dict(orientation="h", y=-0.05))
        ui.chart(ui.style_fig(fig, 340), "donut")


def page_progress():
    opts = {lab: col for col, lab in GROUPS if metrics.has(f, col)}
    if opts:
        lab = st.selectbox("Group by", list(opts))
        g = metrics.group_progress(f, opts[lab])
        if len(g):
            gg = g.head(25).iloc[::-1]
            fig = go.Figure()
            fig.add_bar(y=gg["Group"], x=gg["Planned %"], name="Planned", orientation="h", marker_color=ui.PLANNED)
            fig.add_bar(y=gg["Group"], x=gg["Actual %"], name="Actual", orientation="h", marker_color=ui.ACTUAL)
            fig.update_layout(barmode="group", xaxis=dict(range=[0, 100], title="% complete"))
            ui.chart(ui.style_fig(fig, max(300, 70 + 38 * len(gg))), "grp")
            if len(g) > 25:
                st.caption(f"Chart shows the 25 groups furthest behind; the table has all {len(g)}.")
            ui.table(g)
    else:
        st.info("No WBS, activity code, discipline or resource fields in this file, so group-wise progress is unavailable.")

    st.subheader("S-curve")
    sc = metrics.scurve(f, dd)
    if sc.empty:
        st.info("S-curve needs Baseline Start and Baseline Finish.")
        return
    fig = go.Figure()
    fig.add_scatter(x=sc["Date"], y=sc["Planned %"], name="Planned", mode="lines", line=dict(color=ui.PLANNED, width=3))
    fig.add_scatter(x=sc["Date"], y=sc["Actual % (reconstructed)"], name="Actual (reconstructed, approx.)",
                    mode="lines", line=dict(color=ui.ACTUAL, width=2, dash="dot"))
    if len(history):
        fig.add_scatter(x=history["data_date"], y=history["actual_pct"], name="Actual (saved snapshots)",
                        mode="lines+markers", line=dict(color=ui.ACTUAL, width=3), marker=dict(size=8))
    x = dd_ts.to_pydatetime()
    fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, yref="paper", line=dict(color="#DC2626", dash="dash"))
    fig.add_annotation(x=x, y=1, yref="paper", text="Data date", showarrow=False, yanchor="bottom",
                       font=dict(color="#DC2626"))
    fig.update_yaxes(range=[0, 102], title="% complete")
    ui.chart(ui.style_fig(fig, 420), "scurve")
    st.caption("Planned is linear between baseline start and finish. The reconstructed line is estimated from actual "
               "dates; the solid line is what each saved snapshot really reported.")


def health_checks():
    o = f[f.status_bucket != "Completed"]
    rows = []

    def add(name, val, thr, bad):
        rows.append({"Check": name, "Value": float(val), "Target": thr, "Status": "⚠️ Review" if bad else "✅ OK"})
    if metrics.has(f, "total_float") and len(o):
        v = (o.total_float > 44).mean() * 100
        add("Open activities with float > 44 d (%)", v, "< 5", v >= 5)
    if metrics.has(f, "original_duration") and len(o):
        v = (o.original_duration > 44).mean() * 100
        add("Open activities with duration > 44 d (%)", v, "< 5", v >= 5)
    if "resource" in f:
        v = f.resource.isna().mean() * 100
        add("Activities without a resource (%)", v, "0", v > 0)
    if "wbs" in f:
        v = f.wbs.isna().mean() * 100
        add("Activities without WBS (%)", v, "0", v > 0)
    if metrics.has(f, "actual_start"):
        n = (f.actual_start > dd_ts).sum()
        add("Actual starts after data date", n, "0", n > 0)
    if metrics.has(f, "actual_finish"):
        n = (f.actual_finish > dd_ts).sum()
        add("Actual finishes after data date", n, "0", n > 0)
    add("Duplicate Activity IDs", f.activity_id.duplicated().sum(), "0", f.activity_id.duplicated().any())
    return pd.DataFrame(rows)


def page_schedule():
    t = st.tabs(["Critical", "Delayed", "Look-ahead", "Health", "Since last snapshot"])
    cols = ["activity_id", "activity_name", "wbs", "start", "forecast_finish", "total_float", "finish_variance_days",
            "actual_pct"]
    with t[0]:
        if not metrics.has(f, "total_float"):
            st.warning("Total Float is not in the file, so critical analysis is unavailable. Include it in the export.")
        else:
            o = f[f.status_bucket != "Completed"]
            tf = o.total_float
            parts = [("Critical (float ≤ 0)", o[tf <= 0]), ("Near-critical 1–10 d", o[(tf > 0) & (tf <= 10)]),
                     ("Near-critical 11–20 d", o[(tf > 10) & (tf <= 20)])]
            ui.kpis([dict(label=n, value=f"{len(d):,}") for n, d in parts])
            for i, (n, d) in enumerate(parts):
                with st.expander(f"{n} – {len(d)} activities", expanded=i == 0):
                    ui.table(d.sort_values("total_float"), cols, height=320, all_cols_expander=True)
    with t[1]:
        d = f[f.delayed].sort_values("finish_variance_days", ascending=False)
        st.caption("Open activities whose forecast finish is later than their baseline finish.")
        ui.table(d, cols, height=420, all_cols_expander=True)
    with t[2]:
        weeks = st.slider("Weeks ahead", 1, 12, 4)
        end = dd_ts + pd.Timedelta(weeks=weeks)
        s = f["start"] if "start" in f else pd.Series(pd.NaT, index=f.index)
        e_ = f["forecast_finish"]
        m = (f.status_bucket != "Completed") & (((s >= dd_ts) & (s <= end)) | ((e_ >= dd_ts) & (e_ <= end)))
        st.markdown(f"**{int(m.sum())} open activities start or finish by {end:%d %b %Y}**")
        ui.table(f[m].sort_values("forecast_finish"), cols, height=360, all_cols_expander=True)
        if metrics.has(f, "baseline_start"):
            miss = f[(f.baseline_start <= dd_ts) & (f.status_bucket == "Not Started")]
            st.markdown(f"**Missed starts: {len(miss)}** (baseline start passed, not started)")
            ui.table(miss, cols, height=300)
    with t[3]:
        ui.table(health_checks())
        st.caption("Targets follow common DCMA-style rules of thumb. Logic checks (missing predecessors, leads/lags, "
                   "relationship types) need the TASKPRED table from an XER and are not included yet.")
    with t[4]:
        if not eng:
            st.info("Comparison needs the history database.")
        else:
            prev = db.previous_snapshot(eng, project, dd) if project else None
            if prev is None:
                st.info("No earlier snapshot of this project is saved. Save this period, then upload the next one.")
            else:
                st.caption(f"Compared with the snapshot of {prev['data_date']:%d %b %Y}.")
                show_compare(q_activities(eng, int(prev["snapshot_id"])), f)


def show_compare(old, new):
    m = metrics.compare(old, new)
    slipped = int((m["finish_shift_days"] > 0).sum())
    lost = int((m["float_change"] < 0).sum()) if "float_change" in m else 0
    moved = int((m["progress_change"] > 0).sum())
    ui.kpis([dict(label="Progressed", value=f"{moved:,}"), dict(label="Finish slipped", value=f"{slipped:,}"),
             dict(label="Lost float", value=f"{lost:,}" if "float_change" in m else "n/a"),
             dict(label="New activities", value=f"{int(m['new_activity'].sum()):,}")])
    order = "finish_shift_days"
    cols = ["activity_id", "activity_name", "wbs", "progress_change", "float_change", "finish_shift_days", "actual_pct"]
    st.markdown("**Biggest finish slips**")
    ui.table(m.sort_values(order, ascending=False).head(50), cols, height=360)
    if "float_change" in m:
        st.markdown("**Biggest float erosion**")
        ui.table(m.sort_values("float_change").head(50), cols, height=360)


def page_cost():
    e = metrics.evm(f)
    if not e:
        st.warning("No budgeted cost or units in the file, so earned value is unavailable.")
    else:
        u = e["basis"]
        n = lambda v: "n/a" if v != v else f"{v:,.0f}"
        r = lambda v: "n/a" if v != v else f"{v:.2f}"
        ui.kpis([dict(label=f"Planned value ({u})", value=n(e["pv"])), dict(label="Earned value", value=n(e["ev"])),
                 dict(label="Actual", value=n(e["ac"])), dict(label="Budget at completion", value=n(e["bac"]))])
        ui.kpis([dict(label="SPI", value=r(e["spi"]), sub="schedule: EV / PV"),
                 dict(label="CPI" if u == "cost" else "Productivity", value=r(e["cpi"]), sub="EV / actual " + u),
                 dict(label="TCPI", value=r(e["tcpi"])), dict(label="EAC", value=n(e["eac"]))])
        if u == "units":
            st.caption("No cost in the file, so EVM runs on units. 'Productivity' is earned units per actual unit.")
    if metrics.has(f, "resource"):
        g = metrics.group_progress(f, "resource")
        if len(g):
            st.subheader("Resource-wise progress")
            ui.table(g)
    else:
        st.info("No resource field in this file. Export resource assignments, or use an XER.")


def page_history():
    if not eng:
        st.info(db_error or "History database not available.")
        return
    t = st.tabs(["Trend", "Compare", "Activity", "Portfolio", "Manage"])
    with t[0]:
        if history.empty:
            st.info("No snapshots saved for this project yet. Press **Save to history** in the sidebar.")
        else:
            fig = go.Figure()
            fig.add_scatter(x=history["data_date"], y=history["planned_pct"], name="Planned", mode="lines+markers",
                            line=dict(color=ui.PLANNED, width=3))
            fig.add_scatter(x=history["data_date"], y=history["actual_pct"], name="Actual", mode="lines+markers",
                            line=dict(color=ui.ACTUAL, width=3))
            fig.update_yaxes(range=[0, 102], title="% complete")
            ui.chart(ui.style_fig(fig, 360), "h_prog")
            c1, c2 = st.columns(2)
            with c1:
                fig = go.Figure()
                fig.add_scatter(x=history["data_date"], y=history["spi"], name="SPI", mode="lines+markers")
                fig.add_scatter(x=history["data_date"], y=history["cpi"], name="CPI", mode="lines+markers")
                fig.add_hline(y=1, line_dash="dash", line_color="#94A3B8")
                ui.chart(ui.style_fig(fig, 300), "h_idx")
            with c2:
                slip = (history["forecast_finish"] - history["baseline_finish"]).dt.days
                fig = go.Figure(go.Scatter(x=history["data_date"], y=slip, mode="lines+markers", name="Finish slip (d)",
                                           line=dict(color="#DC2626")))
                fig.update_yaxes(title="days vs baseline")
                ui.chart(ui.style_fig(fig, 300), "h_slip")
            show = history[["data_date", "planned_pct", "actual_pct", "spi", "cpi", "forecast_finish", "delayed",
                            "critical", "baseline_label"]].rename(columns={"data_date": "Data date", "planned_pct": "Planned %",
                            "actual_pct": "Actual %", "spi": "SPI", "cpi": "CPI", "forecast_finish": "Forecast finish",
                            "delayed": "Delayed", "critical": "Critical", "baseline_label": "Baseline"})
            ui.table(show.sort_values("Data date", ascending=False))
    with t[1]:
        if len(history) < 2:
            st.info("Save at least two snapshots of this project to compare them.")
        else:
            ids = list(history["snapshot_id"])
            when = dict(zip(history["snapshot_id"], history["data_date"].dt.strftime("%d %b %Y")))
            c1, c2 = st.columns(2)
            a = c1.selectbox("Earlier", ids, index=len(ids) - 2, format_func=when.get)
            b = c2.selectbox("Later", ids, index=len(ids) - 1, format_func=when.get)
            show_compare(q_activities(eng, a), q_activities(eng, b))
    with t[2]:
        if history.empty:
            st.info("Save snapshots first.")
        else:
            aid = st.selectbox("Activity ID", sorted(df["activity_id"].dropna().astype(str).unique()))
            ah = q_act_hist(eng, project, aid)
            if ah.empty:
                st.info("This activity is not in any saved snapshot.")
            else:
                c1, c2 = st.columns(2)
                for c, col, ttl, k in [(c1, "actual_pct", "Actual %", "a1"), (c2, "total_float", "Total float (d)", "a2")]:
                    with c:
                        fig = go.Figure(go.Scatter(x=ah["data_date"], y=ah[col], mode="lines+markers"))
                        fig.update_layout(title=ttl)
                        ui.chart(ui.style_fig(fig, 280), k)
                ui.table(ah.rename(columns={"data_date": "Data date"}))
    with t[3]:
        pf = q_portfolio(eng)
        if pf.empty:
            st.info("No projects saved yet.")
        else:
            v = pf["actual_pct"] - pf["planned_pct"]
            out = pd.DataFrame({"Project": pf["project_name"], "Data date": pf["data_date"],
                                "Status": [("🔴 Behind" if x < -2 else "🟠 Watch" if x < 0 else "🟢 On / ahead") if x == x else "–" for x in v],
                                "Planned %": pf["planned_pct"], "Actual %": pf["actual_pct"], "Variance %": v,
                                "SPI": pf["spi"], "CPI": pf["cpi"], "Forecast finish": pf["forecast_finish"],
                                "Slip (d)": (pf["forecast_finish"] - pf["baseline_finish"]).dt.days,
                                "Delayed": pf["delayed"], "Critical": pf["critical"]})
            ui.table(out)
            st.caption("Latest saved snapshot of every project.")
    with t[4]:
        if history.empty:
            st.info("Nothing saved for this project.")
        else:
            ids = list(history["snapshot_id"][::-1])
            when = dict(zip(history["snapshot_id"], history["data_date"].dt.strftime("%d %b %Y")))
            sid = st.selectbox("Snapshot to delete", ids, format_func=when.get, key="del_sid")
            if st.checkbox("I understand this cannot be undone", key="del_ok") and st.button("Delete snapshot"):
                db.delete_snapshot(eng, sid)
                st.cache_data.clear()
                st.rerun()
            st.divider()
            if st.checkbox(f"Delete the whole project '{project}'", key="delp_ok") and st.button("Delete project"):
                db.delete_project(eng, project)
                st.cache_data.clear()
                st.rerun()


def page_ai():
    key = ui.secret("GROQ_API_KEY")
    if not key:
        st.warning("Add GROQ_API_KEY to `.streamlit/secrets.toml` (or Streamlit Cloud secrets) to use the AI assistant.")
        return
    main = ui.secret("GROQ_MODEL", ai.DEFAULT_MODEL)
    model = st.selectbox("Model", list(dict.fromkeys([main, ai.FAST_MODEL])),
                         help="The 8B model is faster and has higher free-tier limits.")
    names = st.toggle("Include activity names in what is sent to Groq", value=False,
                      help="Off = only activity IDs, WBS and numbers are sent.")
    groups = {lab: metrics.group_progress(f, col) for col, lab in GROUPS}
    hc = health_checks()
    health = dict(zip(hc["Check"], hc["Value"].round(1))) if len(hc) else {}
    ctx = ai.build_context(project, dd, head, f, groups, history if len(history) else None, names, health)
    st.caption("Only a compact summary is sent to Groq – never the full file.")
    with st.expander("See exactly what is sent"):
        st.code(ctx, language="json")
    sk = f"sum_{project}_{dd}"
    if st.button("✨ Generate executive summary", type="primary"):
        with st.spinner("Asking Groq…"):
            st.session_state[sk] = ai.summarise(key, model, ctx)
    if st.session_state.get(sk):
        st.markdown(st.session_state[sk])
    st.divider()
    st.subheader("Ask about this schedule")
    ck = f"chat_{project}_{dd}"
    msgs = st.session_state.setdefault(ck, [])
    for m in msgs:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    q = st.chat_input("e.g. Which WBS is furthest behind and why might that matter?")
    if q:
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            with st.spinner("Thinking…"):
                a = ai.chat(key, model, ctx, msgs, q)
            st.markdown(a)
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]


def page_data():
    ui.kpis([dict(label="Rows loaded", value=f"{len(df):,}"), dict(label="After filters", value=f"{len(f):,}"),
             dict(label="LOE / WBS-summary removed", value=f"{meta.get('excluded_loe_wbs', 0):,}"),
             dict(label="Duplicate IDs", value=f"{int(df.activity_id.duplicated().sum()):,}")])
    keep = [c for c in df.columns if c not in ("planned_pct",)]
    miss = pd.DataFrame({"Field": keep, "Missing": [int(df[c].isna().sum()) for c in keep],
                         "Filled %": [round(100 * df[c].notna().mean(), 1) for c in keep]})
    ui.table(miss, height=380)
    st.divider()
    if st.button("Prepare Excel report"):
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xl:
            f.drop(columns=["pct_metric", "weight_basis"], errors="ignore").to_excel(xl, "Activities", index=False)
            for col, lab in GROUPS:
                g = metrics.group_progress(f, col)
                if len(g):
                    g.to_excel(xl, f"{lab}_progress"[:31], index=False)
            f[f.delayed].to_excel(xl, "Delayed", index=False)
            if metrics.has(f, "total_float"):
                f[f.critical].to_excel(xl, "Critical", index=False)
        st.session_state["xlsx"] = buf.getvalue()
    if st.session_state.get("xlsx"):
        st.download_button("⬇️ Download Excel report", st.session_state["xlsx"], "p6_progress_report.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


{"Overview": page_overview, "Progress": page_progress, "Schedule": page_schedule, "Cost & Resources": page_cost,
 "History": page_history, "AI Assistant": page_ai, "Data": page_data}[page]()
