import streamlit as st
import pandas as pd
from projectiq.database import init_db, list_projects, get_project, save_project, save_upload, latest_upload, load_activities, list_lessons, add_lesson, list_risks, add_risk, portfolio_summary, delete_project, upload_history, save_ai_output, update_ai_output, latest_ai_output
from projectiq.parsers import parse_schedule
from projectiq.analytics import enrich_activities, project_metrics, portfolio_frame
from projectiq.reports import build_excel_report
from projectiq.ai import summarize_schedule, ask_schedule
from projectiq.compare import compare_uploads
from projectiq.agent import Ctx, run_agent
from datetime import date, timedelta
import json
from projectiq.charts import fig_scurve, fig_gauge, fig_status, fig_late, fig_workload
from projectiq.pdf_report import build_project_pdf
from projectiq.ui import apply_theme, kpi, section_title

st.set_page_config(page_title="ProjectIQ | Project Intelligence", page_icon="◈", layout="wide", initial_sidebar_state="expanded")
init_db()
apply_theme()

if "page" not in st.session_state:
    st.session_state.page = "Portfolio"

with st.sidebar:
    st.markdown("# ◈ PROJECTIQ")
    st.caption("PROJECT INTELLIGENCE PLATFORM")
    st.markdown("---")
    pages = ["Portfolio", "Project Repository", "Progress Monitoring", "Schedule Agent", "Risk & Issues", "Lessons Learned", "Reports & Data"]
    for p in pages:
        if st.button(p, key=f"nav_{p}", use_container_width=True,
                     type="primary" if st.session_state.page == p else "secondary"):
            st.session_state.page = p
    st.markdown("---")
    st.caption("CONTROL • PERFORMANCE • KNOWLEDGE")
    st.caption("Prototype v0.1 · Evidence-first analytics")

page = st.session_state.page
projects = list_projects()
section_title("PROJECTIQ", {
    "Portfolio":"Executive Portfolio Intelligence",
    "Project Repository":"Central Project Repository",
    "Progress Monitoring":"Schedule & Progress Controls",
    "Schedule Agent":"AI Schedule Agent: Review, Draft, Approve",
    "Risk & Issues":"Risk, Issue & Escalation Register",
    "Lessons Learned":"Organizational Project Intelligence",
    "Reports & Data":"Reporting & Data Governance"
}[page], "A connected view of project delivery, performance and institutional knowledge.")

if page == "Portfolio":
    summary = portfolio_summary()
    c = st.columns(4)
    kpi(c[0], "TOTAL PROJECTS", summary["total"], "Registered project records")
    kpi(c[1], "ONGOING", summary["ongoing"], "Active delivery")
    kpi(c[2], "COMPLETED", summary["completed"], "Closed projects")
    kpi(c[3], "NOT STARTED", summary["not_started"], "Awaiting commencement")
    st.markdown("")
    with st.expander("How to use ProjectIQ: add a project and upload a schedule", expanded=not projects):
        st.markdown(
            "**To add a new project**\n\n"
            "1. Click **Project Repository** in the left menu.\n\n"
            "2. Type a **new Project ID** (for example PRJ-02) and the **Project name**, then click **Save project record**.\n\n"
            "**To upload its schedule**\n\n"
            "3. Click **Progress Monitoring**, choose the project, and drag your **.xer** or **.xml** file into the upload box.\n\n"
            "4. Pick the schedule **data date**, then click **Analyse & save schedule**.\n\n"
            "**To see the results**\n\n"
            "5. Progress, late and critical activities show in **Progress Monitoring**. Click **Generate AI summary** for a short written summary. This Portfolio page shows all your projects together.\n\n"
            "*Each project needs its own Project ID. Using the same ID again updates that project. Uploading a new schedule for the same project keeps the old ones in its history.*"
        )
    pf = portfolio_frame()
    if not pf.empty:
        import plotly.express as px
        st.markdown("#### Portfolio register")
        st.dataframe(pf[["project_id","project_name","category","department","status","manager"]], use_container_width=True, hide_index=True)
        st.markdown("#### Portfolio status")
        counts = pf["status"].fillna("Unknown").value_counts().rename_axis("Status").reset_index(name="Projects")
        fig = px.pie(counts, names="Status", values="Projects", hole=.68,
                     color_discrete_sequence=["#35C7F3","#8B7CFF","#28C997","#F4B860","#F16C83"])
        fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=10,b=10,l=10,r=10), legend_title="", height=320)
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No projects registered yet. Follow the steps above to add your first project.")
    st.markdown("#### Management attention")
    st.caption("This section only flags evidence available in uploaded schedule data. It does not infer undocumented project risks.")
    attention = []
    for p in projects:
        acts = load_activities(p["project_id"])
        if not acts.empty:
            enriched = enrich_activities(acts)
            late = int(enriched.get("is_late", []).sum()) if "is_late" in enriched else 0
            critical = int(enriched.get("is_critical", []).sum()) if "is_critical" in enriched else 0
            if late or critical:
                attention.append({"Project":p["project_name"],"Project ID":p["project_id"],"Late activities":late,"Critical / near-critical":critical})
    if attention:
        st.dataframe(attention, use_container_width=True, hide_index=True)
    else:
        st.success("No schedule-based intervention flags identified from the currently uploaded schedules.")

elif page == "Project Repository":
    st.markdown("#### Register a project")
    st.caption("Step 1 of 2: save the project here. Step 2: upload its schedule file in **Progress Monitoring** (left menu).")
    with st.form("new_project", clear_on_submit=True):
        a,b,c = st.columns(3)
        pid = a.text_input("Project ID *", placeholder="Example: PRJ-01 (required)")
        name = b.text_input("Project name *", placeholder="Example: Riyadh Office Tower (required)")
        category = c.text_input("Category", placeholder="Example: Construction")
        d,e,f = st.columns(3)
        owner = d.text_input("Owner / Client", placeholder="Who the project is for")
        dept = e.text_input("Department", placeholder="Example: Projects")
        manager = f.text_input("Project manager", placeholder="Manager name")
        g,h,i = st.columns(3)
        status = g.selectbox("Status", ["Not Started","Ongoing","On Hold","Completed","Cancelled"])
        stage = h.selectbox("Lifecycle stage", ["Initiation","Planning","Engineering","Procurement","Construction","Commissioning","Handover","Closeout"])
        budget = i.number_input("Approved budget (optional)", min_value=0.0, step=1000.0)
        scope = st.text_area("Scope / description", placeholder="Optional: one or two lines about the project")
        submitted = st.form_submit_button("Save project record", type="primary")
        if submitted:
            if not pid.strip() or not name.strip():
                st.error("Project ID and project name are required.")
            else:
                try:
                    save_project(pid.strip(), name.strip(), category, owner, dept, manager, status, stage, budget or None, scope)
                    st.success("Project record saved. Next: open Progress Monitoring (left menu) to upload its schedule file.")
                    st.rerun()
                except Exception as ex:
                    st.error(f"Could not save project: {ex}")
    st.markdown("---")
    st.markdown("#### Project records")
    if projects:
        for p in projects:
            with st.expander(f"{p['project_id']}  ·  {p['project_name']}  ·  {p['status']}"):
                st.write(f"**Owner:** {p.get('owner') or 'Not recorded'}  |  **Department:** {p.get('department') or 'Not recorded'}  |  **Manager:** {p.get('manager') or 'Not recorded'}")
                st.write(f"**Category:** {p.get('category') or 'Not recorded'}  |  **Stage:** {p.get('stage') or 'Not recorded'}")
                st.write(f"**Approved budget:** {p.get('budget') if p.get('budget') is not None else 'Not available'}")
                st.write(p.get("scope") or "No scope description recorded.")
                st.caption(f"Created: {p.get('created_at','')}")
                _st_list = ["Not Started","Ongoing","On Hold","Completed","Cancelled"]
                _sg_list = ["Initiation","Planning","Engineering","Procurement","Construction","Commissioning","Handover","Closeout"]
                _ix = lambda lst, v: lst.index(v) if v in lst else 0
                _k = p["project_id"]
                with st.form(f"edit_{_k}"):
                    st.markdown("**Edit this project** (the Project ID cannot be changed)")
                    x1,x2,x3 = st.columns(3)
                    e_name = x1.text_input("Project name *", value=p.get("project_name") or "", key=f"e_name_{_k}")
                    e_cat = x2.text_input("Category", value=p.get("category") or "", key=f"e_cat_{_k}")
                    e_owner = x3.text_input("Owner / Client", value=p.get("owner") or "", key=f"e_owner_{_k}")
                    y1,y2,y3 = st.columns(3)
                    e_dept = y1.text_input("Department", value=p.get("department") or "", key=f"e_dept_{_k}")
                    e_mgr = y2.text_input("Project manager", value=p.get("manager") or "", key=f"e_mgr_{_k}")
                    e_budget = y3.number_input("Approved budget (optional)", min_value=0.0, step=1000.0, value=float(p.get("budget") or 0.0), key=f"e_bud_{_k}")
                    z1,z2 = st.columns(2)
                    e_status = z1.selectbox("Status", _st_list, index=_ix(_st_list, p.get("status")), key=f"e_status_{_k}")
                    e_stage = z2.selectbox("Lifecycle stage", _sg_list, index=_ix(_sg_list, p.get("stage")), key=f"e_stage_{_k}")
                    e_scope = st.text_area("Scope / description", value=p.get("scope") or "", key=f"e_scope_{_k}")
                    if st.form_submit_button("Save changes", type="primary"):
                        if not e_name.strip():
                            st.error("Project name is required.")
                        else:
                            try:
                                save_project(_k, e_name.strip(), e_cat, e_owner, e_dept, e_mgr, e_status, e_stage, e_budget or None, e_scope)
                                st.rerun()
                            except Exception as ex:
                                st.error(f"Could not save changes: {ex}")
                st.markdown("**Delete this project**")
                _ok = st.checkbox("Yes, delete this project with all its schedules, risks and lessons. This cannot be undone.", key=f"cf_{_k}")
                if st.button("Delete project", key=f"del_{_k}", disabled=not _ok):
                    try:
                        with st.spinner("Deleting..."):
                            delete_project(_k)
                        st.rerun()
                    except Exception as ex:
                        st.error(f"Could not delete project: {ex}")
    else:
        st.info("The repository is empty.")

elif page == "Progress Monitoring":
    if not projects:
        st.info("Register a project first. Save your project in Project Repository, then come back here to upload the schedule file.")
        if st.button("Go to Project Repository", type="primary"):
            st.session_state.page = "Project Repository"
            st.rerun()
    else:
        options = {f"{p['project_id']} — {p['project_name']}":p["project_id"] for p in projects}
        selected = st.selectbox("Select project", list(options))
        project_id = options[selected]
        project = get_project(project_id)
        st.markdown("#### Upload your schedule file")
        st.info("**How to upload**\n\n1. Choose your project above.\n\n2. Drag your file into the box below, or click **Browse files**.\n\n3. Pick the schedule data date, then click **Analyse & save schedule**.\n\n**Accepted files:** Primavera P6 export (**.xer**) and Microsoft Project XML (**.xml**). PDF, Excel and .mpp files are not accepted yet. In P6, use File → Export → XER.")
        with st.form("upload_schedule"):
            file = st.file_uploader("Drag and drop your .xer or .xml file here", type=["xer","xml"])
            data_date = st.date_input("Schedule data date")
            note = st.text_input("Upload note / reporting period")
            go = st.form_submit_button("Analyse & save schedule", type="primary")
            if go:
                if not file:
                    st.error("Choose a .xer or .xml file.")
                else:
                    try:
                        parsed, meta = parse_schedule(file.getvalue(), file.name)
                        if parsed.empty:
                            st.error("No usable activities were found. Check that this is a valid P6 XER or MS Project XML export.")
                        else:
                            enriched = enrich_activities(parsed, data_date=str(data_date))
                            upload_id = save_upload(project_id, file.name, file.getvalue(), str(data_date), note, meta, enriched)
                            st.success(f"Imported {len(enriched)} activities. Upload version {upload_id} is stored in project history.")
                            st.rerun()
                    except Exception as ex:
                        st.error(f"Import failed: {ex}")
        latest = latest_upload(project_id)
        if latest:
            st.markdown("---")
            st.markdown(f"#### Latest schedule · {latest['filename']}")
            st.caption(f"Uploaded: {latest['uploaded_at']} · Data date: {latest['data_date']} · Source: {latest['source_type']}")
            acts = load_activities(project_id, latest["upload_id"])
            if not acts.empty:
                enriched = enrich_activities(acts, data_date=latest["data_date"])
                m = project_metrics(enriched, latest["data_date"])
                a,b,c,d = st.columns(4)
                kpi(a,"WEIGHTED ACTUAL PROGRESS",f"{m['actual_progress']:.1f}%" if m["actual_progress"] is not None else "N/A",m["progress_basis"])
                kpi(b,"PLANNED PROGRESS",f"{m['planned_progress']:.1f}%" if m["planned_progress"] is not None else "N/A","Baseline dates required")
                kpi(c,"PROGRESS VARIANCE",f"{m['progress_variance']:+.1f} pp" if m["progress_variance"] is not None else "N/A","Actual minus planned")
                kpi(d,"FORECAST FINISH",m["forecast_finish"] or "N/A","Analytical estimate from remaining task dates")
                bf = enriched["baseline_finish_dt"].dropna().max() if "baseline_finish_dt" in enriched else None
                ff = pd.to_datetime(m["forecast_finish"], errors="coerce") if m.get("forecast_finish") else None
                slip = (ff - bf).days if (bf is not None and ff is not None and pd.notna(bf) and pd.notna(ff)) else None
                m["baseline_finish"] = bf.strftime("%Y-%m-%d") if bf is not None and pd.notna(bf) else None
                m["finish_slip_days"] = slip
                e1,e2,e3,e4 = st.columns(4)
                kpi(e1,"BASELINE FINISH",m["baseline_finish"] or "N/A","Original planned finish from the P6 file")
                kpi(e2,"FINISH SLIP",(f"{slip:+d} days" if slip is not None else "N/A"),"Forecast finish minus baseline finish. Plus means later than planned")
                st.markdown("#### Progress charts")
                try:
                    _cfg = {"displayModeBar": False}
                    _sc = fig_scurve(enriched, latest["data_date"])
                    if _sc is not None:
                        st.plotly_chart(_sc, use_container_width=True, config=_cfg)
                        st.caption("Purple dashed line: the original baseline plan. Blue line: actual progress up to the data date. Orange dotted line: forecast from the current schedule dates. The two dots at the data date match the boxes above. The blue line before the data date is estimated from each activity's start and finish dates.")
                    else:
                        st.info("The S-curve needs baseline and start/finish dates in the schedule file.")
                    ch1, ch2 = st.columns(2)
                    _g = fig_gauge(m["actual_progress"], m["planned_progress"])
                    if _g is not None:
                        ch1.plotly_chart(_g, use_container_width=True, config=_cfg)
                    _s = fig_status(enriched)
                    if _s is not None:
                        ch2.plotly_chart(_s, use_container_width=True, config=_cfg)
                    ch3, ch4 = st.columns(2)
                    _l = fig_late(enriched, latest["data_date"])
                    if _l is not None:
                        ch3.plotly_chart(_l, use_container_width=True, config=_cfg)
                    else:
                        ch3.success("No overdue activities at the data date.")
                    _w = fig_workload(enriched)
                    if _w is not None:
                        ch4.plotly_chart(_w, use_container_width=True, config=_cfg)
                except Exception as ex:
                    st.warning(f"Charts are not available for this schedule: {ex}")
                st.markdown("#### AI project summary")
                st.caption("Writes a short plain-English summary from the numbers above. It only uses your uploaded schedule data.")
                ai_key = f"ai_summary_{project_id}_{latest['upload_id']}"
                if ai_key not in st.session_state:
                    try:
                        _saved = latest_ai_output(project_id, latest["upload_id"], "summary")
                        if _saved:
                            st.session_state[ai_key] = _saved["content"]
                            st.session_state[ai_key + "_when"] = _saved["created_at"]
                    except Exception:
                        pass   # saving table not created yet
                if st.button("Generate AI summary", key="btn_ai_summary", type="primary"):
                    with st.spinner("Reading your schedule..."):
                        try:
                            st.session_state[ai_key] = summarize_schedule(project, latest, m, enriched)
                            st.session_state.pop(ai_key + "_when", None)
                            try:
                                save_ai_output(project_id, latest["upload_id"], "summary", st.session_state[ai_key])
                            except Exception:
                                st.caption("This summary was not saved. Run supabase_ai_outputs.sql in Supabase to keep summaries.")
                        except Exception as ex:
                            st.error(f"AI summary failed: {ex}")
                if st.session_state.get(ai_key):
                    st.markdown(st.session_state[ai_key])
                    if st.session_state.get(ai_key + "_when"):
                        st.caption(f"Saved summary from {str(st.session_state[ai_key + '_when']).replace('T', ' ')} UTC. Click Generate AI summary for a fresh one.")
                    st.caption("AI-generated from the uploaded schedule. Please check important points before sharing.")
                st.markdown("#### Ask your schedule")
                st.caption("Type a question about this schedule. Examples: Which critical activities finish in the next 30 days? Which activities mention excavation? How many activities are late?")
                qa_key = f"qa_{project_id}_{latest['upload_id']}"
                with st.form("ask_form", clear_on_submit=True):
                    question = st.text_input("Your question")
                    asked = st.form_submit_button("Ask", type="primary")
                if asked and question.strip():
                    with st.spinner("Searching your schedule..."):
                        try:
                            answer = ask_schedule(question.strip(), project, latest, m, enriched)
                            st.session_state.setdefault(qa_key, []).insert(0, (question.strip(), answer))
                        except Exception as ex:
                            st.error(f"Could not answer: {ex}")
                for q_text, a_text in st.session_state.get(qa_key, [])[:5]:
                    st.markdown(f"**Q: {q_text}**")
                    st.markdown(a_text)
                st.markdown("#### One-page PDF report")
                st.caption("Click Generate AI summary first if you want the written summary included in the PDF.")
                try:
                    pdf_bytes = build_project_pdf(project, latest, m, enriched, st.session_state.get(ai_key))
                    st.download_button("Download one-page PDF report", pdf_bytes, file_name=f"{project_id}_ProjectIQ_report.pdf", mime="application/pdf")
                except Exception as ex:
                    st.warning(f"PDF report is not available: {ex}")
                st.markdown("#### Compare two schedule updates")
                hist = [u for u in upload_history() if u["project_id"] == project_id]
                if len(hist) < 2:
                    st.info("Upload a second schedule update for this project, then you can compare it with the first one here.")
                else:
                    ulabels = {f"Update {u['upload_id']} · data date {u['data_date']} · {u['filename']}": u for u in hist}
                    unames = list(ulabels)
                    cc1, cc2 = st.columns(2)
                    old_pick = cc1.selectbox("Older update", unames, index=min(1, len(unames)-1))
                    new_pick = cc2.selectbox("Newer update", unames, index=0)
                    cmp_key = f"cmp_{project_id}"
                    if old_pick == new_pick:
                        st.warning("Choose two different updates.")
                    elif st.button("Compare these updates", key="btn_compare", type="primary"):
                        with st.spinner("Comparing..."):
                            try:
                                uo, un = ulabels[old_pick], ulabels[new_pick]
                                df_o = load_activities(project_id, uo["upload_id"])
                                df_n = load_activities(project_id, un["upload_id"])
                                st.session_state[cmp_key] = (old_pick, new_pick, *compare_uploads(df_o, uo["data_date"], df_n, un["data_date"]))
                            except Exception as ex:
                                st.error(f"Comparison failed: {ex}")
                    res = st.session_state.get(cmp_key)
                    if res and res[0] == old_pick and res[1] == new_pick:
                        st.dataframe(res[2], use_container_width=True, hide_index=True)
                        for note in res[4]:
                            st.caption(note)
                        st.markdown("**Activities that changed** (biggest finish-date moves first, up to 50)")
                        if res[3].empty:
                            st.info("No activity changes found between these two updates.")
                        else:
                            st.dataframe(res[3], use_container_width=True, hide_index=True)
                st.markdown("#### Schedule activity register")
                cols = [x for x in ["activity_id","wbs","activity_name","status","start","finish","actual_start","actual_finish","physical_pct","duration_pct","planned_pct","is_late","is_critical","total_float_days"] if x in enriched.columns]
                st.dataframe(enriched[cols], use_container_width=True, hide_index=True)
                st.download_button("Download activity analysis (CSV)", enriched.to_csv(index=False).encode("utf-8-sig"), file_name=f"{project_id}_activity_analysis.csv", mime="text/csv")
                st.caption("Progress weighting uses original/target duration where available. Physical % complete is preferred; otherwise duration % complete is used. Planned progress is only calculated when baseline dates exist. Criticality is based on source critical flags or non-positive total float, when present.")
            else:
                st.warning("No activity rows are stored for the latest upload.")
        else:
            st.info("No schedule has been uploaded for this project yet.")

elif page == "Schedule Agent":
    if not projects:
        st.info("Register a project and upload a schedule first. The agent reviews an uploaded schedule.")
    else:
        ag_options = {f"{p['project_id']} — {p['project_name']}": p["project_id"] for p in projects}
        ag_sel = st.selectbox("Select project", list(ag_options), key="agent_project")
        ag_pid = ag_options[ag_sel]
        ag_project = get_project(ag_pid)
        ag_latest = latest_upload(ag_pid)
        if not ag_latest:
            st.info("This project has no schedule yet. Upload one in Progress Monitoring, then come back here.")
            if st.button("Go to Progress Monitoring", type="primary", key="ag_goto_pm"):
                st.session_state.page = "Progress Monitoring"
                st.rerun()
        else:
            st.info("**What the Schedule Agent does**\n\nIt reviews the latest schedule by itself. It chooses which checks to run (late activities, critical path, negative float, upcoming finishes, comparison with the previous update), "
                    "writes a findings report, and drafts risk and lesson records. **It never saves anything on its own. You approve every record first.**")
            ctx_key = f"agent_ctx_{ag_pid}_{ag_latest['upload_id']}"
            if ctx_key not in st.session_state:
                with st.spinner("Loading the schedule..."):
                    ag_acts = load_activities(ag_pid, ag_latest["upload_id"])
                    ag_enr = enrich_activities(ag_acts, data_date=ag_latest["data_date"])
                    ag_m = project_metrics(ag_enr, ag_latest["data_date"])
                    ag_bf = ag_enr["baseline_finish_dt"].dropna().max() if "baseline_finish_dt" in ag_enr else None
                    ag_ff = pd.to_datetime(ag_m["forecast_finish"], errors="coerce") if ag_m.get("forecast_finish") else None
                    ag_m["baseline_finish"] = ag_bf.strftime("%Y-%m-%d") if ag_bf is not None and pd.notna(ag_bf) else None
                    ag_m["finish_slip_days"] = (ag_ff - ag_bf).days if (ag_bf is not None and ag_ff is not None and pd.notna(ag_bf) and pd.notna(ag_ff)) else None
                    st.session_state[ctx_key] = (ag_acts, ag_enr, ag_m)
            ag_acts, ag_enr, ag_m = st.session_state[ctx_key]
            ag_hist = [u for u in upload_history() if u["project_id"] == ag_pid and u["upload_id"] != ag_latest["upload_id"]]
            ag_prev = ag_hist[0] if ag_hist else None
            run_key = f"agent_run_{ag_pid}_{ag_latest['upload_id']}"
            res = st.session_state.get(run_key)
            if res is None:
                try:
                    _sv = latest_ai_output(ag_pid, ag_latest["upload_id"], "agent")
                    if _sv:
                        res = json.loads(_sv["content"])
                        res["output_id"], res["saved_at"] = _sv["output_id"], _sv["created_at"]
                        st.session_state[run_key] = res
                except Exception:
                    res = None   # saving table not created yet

            def persist_run(r):
                """Keeps the saved copy in step with the drafts' approve/reject status."""
                try:
                    if r.get("output_id"):
                        update_ai_output(r["output_id"], {k: r[k] for k in ("report", "trace", "drafts", "mode")})
                except Exception:
                    pass

            # workflow tracker
            drafts_now = res["drafts"] if res else []
            n_saved = sum(d["status"] == "saved" for d in drafts_now)
            n_pending = sum(d["status"] == "pending" for d in drafts_now)
            flow = [
                ("1. Observe", "Schedule loaded", True),
                ("2. Analyse", "Agent runs checks", bool(res)),
                ("3. Report", "Findings written", bool(res)),
                ("4. Draft", f"{len(drafts_now)} records drafted", bool(res) and len(drafts_now) > 0),
                ("5. Approve", "You review", bool(res) and len(drafts_now) > 0 and n_pending == 0),
                ("6. Save", f"{n_saved} saved to registers", n_saved > 0),
            ]
            fcols = st.columns(6)
            for col, (name, sub, done) in zip(fcols, flow):
                col.markdown(f"**{'✅' if done else '⬜'} {name}**  \n<span style='color:#91A5BE;font-size:.8rem'>{sub}</span>", unsafe_allow_html=True)
            st.caption(f"Schedule: {ag_latest['filename']} · data date {ag_latest['data_date']} · "
                       + (f"previous update found (data date {ag_prev['data_date']})" if ag_prev else "no previous update to compare"))

            if st.button("Run Schedule Agent", type="primary", key="btn_run_agent"):
                ag_ctx = Ctx(ag_project, ag_latest, ag_acts, ag_enr, ag_m, prev=ag_prev,
                             loader=(lambda uid, _p=ag_pid: load_activities(_p, uid)))
                with st.status("Schedule Agent is working...", expanded=True) as status:
                    def on_step(entry):
                        icon = {"tool": "🔧", "draft": "📝", "info": "🧭"}.get(entry["kind"], "•")
                        st.write(f"{icon} **{entry['title']}**  \n{entry['detail']}")
                    try:
                        new_run = run_agent(ag_ctx, on_step=on_step)
                        try:
                            new_run["output_id"] = save_ai_output(ag_pid, ag_latest["upload_id"], "agent",
                                                                  {k: new_run[k] for k in ("report", "trace", "drafts", "mode")})
                        except Exception:
                            st.caption("This run was not saved. Run supabase_ai_outputs.sql in Supabase to keep agent runs.")
                        st.session_state[run_key] = new_run
                        status.update(label="Agent finished", state="complete", expanded=False)
                    except Exception as ex:
                        status.update(label="Agent stopped", state="error")
                        st.error(f"The agent could not finish: {ex}")
                res = st.session_state.get(run_key)

            if res:
                if res.get("saved_at"):
                    st.info(f"Showing the saved agent run from {str(res['saved_at']).replace('T', ' ')} UTC. Click **Run Schedule Agent** for a fresh review.")
                if res["mode"] == "guided":
                    st.caption("Guided mode: the model could not format tool calls this time, so the same checks ran in a fixed order.")
                with st.expander(f"Agent activity log ({len(res['trace'])} steps)", expanded=False):
                    for entry in res["trace"]:
                        icon = {"tool": "🔧", "draft": "📝", "info": "🧭"}.get(entry["kind"], "•")
                        st.markdown(f"{icon} **{entry['title']}**  \n{entry['detail']}")
                st.markdown("#### Agent report")
                st.markdown(res["report"] or "The agent returned no report.")
                st.caption("AI-generated from the uploaded schedule. Check important points before sharing.")

                st.markdown("#### Review and approve the drafted records")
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
                                    add_risk(ag_pid, t_in, d_in + f"\n\nSource: ProjectIQ Schedule Agent, schedule data date {ag_latest['data_date']}. Approved by a user.",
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
                                    add_lesson(ag_pid, dft["category"], i_in, "", im_in, "", r_in,
                                               f"ProjectIQ Schedule Agent review, schedule data date {ag_latest['data_date']}. Approved by a user.")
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

elif page == "Risk & Issues":
    st.markdown("#### Register a risk or issue")
    if not projects:
        st.info("Register a project before adding risks or issues.")
    else:
        with st.form("risk_form", clear_on_submit=True):
            project_map = {f"{p['project_id']} — {p['project_name']}":p["project_id"] for p in projects}
            proj = st.selectbox("Project", list(project_map))
            title = st.text_input("Risk / issue title *")
            description = st.text_area("Description")
            kind = st.selectbox("Type", ["Risk","Issue"])
            impact = st.selectbox("Impact", ["Low","Medium","High","Critical"])
            probability = st.selectbox("Probability", ["Low","Medium","High","Not assessed"])
            owner = st.text_input("Owner")
            mitigation = st.text_area("Mitigation / corrective action")
            due = st.date_input("Target resolution date")
            status = st.selectbox("Status", ["Open","In Progress","Mitigated","Closed"])
            if st.form_submit_button("Save register item", type="primary"):
                if not title.strip():
                    st.error("A title is required.")
                else:
                    add_risk(project_map[proj], title, description, kind, impact, probability, owner, mitigation, str(due), status)
                    st.success("Register item saved.")
                    st.rerun()
    risks = list_risks()
    st.markdown("---")
    st.markdown("#### Risk & issue register")
    if risks:
        st.dataframe(risks, use_container_width=True, hide_index=True)
    else:
        st.info("No risks or issues have been recorded. The platform will not invent them from missing data.")

elif page == "Lessons Learned":
    st.markdown("#### Capture an organizational lesson")
    if not projects:
        st.info("Register a project before recording a lesson.")
    else:
        with st.form("lesson_form", clear_on_submit=True):
            project_map = {f"{p['project_id']} — {p['project_name']}":p["project_id"] for p in projects}
            proj = st.selectbox("Originating project", list(project_map))
            category = st.selectbox("Category", ["Engineering & Technical","Planning & Scheduling","Procurement & Long-Lead Items","Contractor & Consultant","Scope & Cost","Construction & Commissioning","Handover","Contractual & Stakeholder"])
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
                    add_lesson(project_map[proj], category, issue, cause, impact, action, recommendation, evidence)
                    st.success("Lesson saved with originating project traceability.")
                    st.rerun()
    lessons = list_lessons()
    st.markdown("---")
    st.markdown("#### Lessons database")
    if lessons:
        st.dataframe(lessons, use_container_width=True, hide_index=True)
        st.caption("Recurring-issue classification is intentionally not automated in this starter version. Similarity and frequency require evidence review before being labelled recurring.")
    else:
        st.info("No lessons have been captured yet.")

elif page == "Reports & Data":
    st.markdown("#### Download portfolio workbook")
    st.caption("The workbook includes project records, latest activity schedules, risks, lessons and upload history where available.")
    if st.button("Generate Excel report", type="primary"):
        try:
            data = build_excel_report()
            st.download_button("Download ProjectIQ portfolio report", data, file_name="ProjectIQ_Portfolio_Report.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        except Exception as ex:
            st.error(f"Report generation failed: {ex}")
    st.markdown("---")
    st.markdown("#### Data governance")
    st.info("Each uploaded schedule is retained as a separate version with its original file bytes, filename, data date and parsed activity records. Re-uploading a schedule does not create a new project when the same Project ID is selected.")
    st.markdown("""
    **Current import boundaries**
    - P6: XER text exports. XML exports are not yet supported.
    - Microsoft Project: XML / MSPDI exports. Native MPP files require conversion to XML first.
    - Schedule calculations depend on fields present in the source file.
    - Full CPM recalculation, resource loading, cost performance (EV/PV/AC), and automatic AI document extraction are planned extensions, not claimed as implemented.
    """)
