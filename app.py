import streamlit as st
from projectiq.database import init_db, list_projects, get_project, save_project, save_upload, latest_upload, load_activities, list_lessons, add_lesson, list_risks, add_risk, portfolio_summary
from projectiq.parsers import parse_schedule
from projectiq.analytics import enrich_activities, project_metrics, portfolio_frame
from projectiq.reports import build_excel_report
from projectiq.ai import summarize_schedule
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
    pages = ["Portfolio", "Project Repository", "Progress Monitoring", "Risk & Issues", "Lessons Learned", "Reports & Data"]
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
    import pandas as pd
    pf = pd.DataFrame(projects)
    for _col in ["project_id","project_name","category","department","status","manager"]:
        if _col not in pf.columns:
            pf[_col] = None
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
                st.markdown("#### AI project summary")
                st.caption("Writes a short plain-English summary from the numbers above. It only uses your uploaded schedule data.")
                ai_key = f"ai_summary_{project_id}_{latest['upload_id']}"
                if st.button("Generate AI summary", key="btn_ai_summary", type="primary"):
                    with st.spinner("Reading your schedule..."):
                        try:
                            st.session_state[ai_key] = summarize_schedule(project, latest, m, enriched)
                        except Exception as ex:
                            st.error(f"AI summary failed: {ex}")
                if st.session_state.get(ai_key):
                    st.markdown(st.session_state[ai_key])
                    st.caption("AI-generated from the uploaded schedule. Please check important points before sharing.")
                st.markdown("#### Schedule activity register")
                cols = [x for x in ["activity_id","wbs","activity_name","status","start","finish","actual_start","actual_finish","physical_pct","duration_pct","planned_pct","is_late","is_critical","total_float_days"] if x in enriched.columns]
                st.dataframe(enriched[cols], use_container_width=True, hide_index=True)
                st.download_button("Download activity analysis (CSV)", enriched.to_csv(index=False).encode("utf-8-sig"), file_name=f"{project_id}_activity_analysis.csv", mime="text/csv")
                st.caption("Progress weighting uses original/target duration where available. Physical % complete is preferred; otherwise duration % complete is used. Planned progress is only calculated when baseline dates exist. Criticality is based on source critical flags or non-positive total float, when present.")
            else:
                st.warning("No activity rows are stored for the latest upload.")
        else:
            st.info("No schedule has been uploaded for this project yet.")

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
    st.markdown('''
    **Current import boundaries**
    - P6: XER text exports. XML exports are not yet supported.
    - Microsoft Project: XML / MSPDI exports. Native MPP files require conversion to XML first.
    - Schedule calculations depend on fields present in the source file.
    - Full CPM recalculation, resource loading, cost performance (EV/PV/AC), and automatic AI document extraction are planned extensions, not claimed as implemented.
    ''')
