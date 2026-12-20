# ProjectIQ

**Upload a Primavera P6 or MS Project schedule and see where the project was planned to be, where it is, and where it is going. An AI agent reviews the schedule and drafts risks and lessons for your approval.**

## Pages

| Page | What it does |
|---|---|
| Portfolio Dashboard | Totals, delayed projects, budget and spend, open risks, project table with progress bars, status mix |
| Project Repository | One record per project, missing-field count, CSV download, delete a project |
| Project Dashboard | Progress, planned, variance, late and critical counts, finish slip, S-curve, snapshot history, editable project record, delete data |
| Compare | Projects side by side, or two schedule snapshots of one project |
| Progress Monitoring | Filters (WBS, status, sub-WBS, activity codes, resources) and ten tabs: Executive Summary, Progress Analysis, WBS & Codes, Resources, Schedule Performance, Monthly Progress, Data Validation, Excel Reports, AI Insights, Methodology |
| Schedule Agent | Agentic AI with a six-step workflow and human approval |
| Risk & Issues | Register of risks and issues |
| Lessons Learned | Lessons database linked to projects |

## Schedule Agent (agentic AI + workflow)
1. **Observe:** loads the latest schedule snapshot.
2. **Analyse:** the AI chooses which tools to call (late activities, critical path, negative float, upcoming finishes, search, comparison with the previous snapshot) and keeps investigating from the results.
3. **Report:** writes findings and recommended actions.
4. **Draft:** drafts risk and lesson records, only from evidence returned by the tools.
5. **Approve:** a person edits, approves or rejects every draft. The agent can never save anything by itself.
6. **Save:** approved records go into Risk & Issues and Lessons Learned. Runs are saved, with a live activity log.

If the model cannot format a tool call, the app falls back to a guided mode that runs the same checks in a fixed order.

## Using it
1. In the sidebar, upload a `.xer` or `.xml` file. Check the detected project name and data date, then click **Save snapshot**. A file with the same project name is added as a new snapshot and history is kept.
2. Or click **Load demo** to create four clearly labelled DEMO projects. **Clear demo** removes them.
3. Open Project Dashboard and Progress Monitoring. Use the filters and tabs.
4. Open Schedule Agent and click **Run Schedule Agent**.

## Technology
Streamlit, Supabase (PostgreSQL), Groq (tool-calling AI), Plotly, ReportLab, pandas.

## Setup
1. Supabase SQL Editor: run `supabase_setup.sql` (first time only), then `supabase_v2.sql`.
2. Secrets (Streamlit Cloud: app Settings, Secrets; local: `.streamlit/secrets.toml`). Never put keys on GitHub:
   ```
   SUPABASE_URL = "https://your-project-id.supabase.co"
   SUPABASE_KEY = "your-supabase-publishable-key"
   GROQ_API_KEY = "your-groq-key"
   ```
3. `pip install -r requirements.txt`, then `streamlit run app.py`.

## Known limits
- XER target dates are used as the baseline. An MS Project file can carry a real baseline.
- One schedule file stores only today's progress, so the actual curve before the data date is estimated from actual dates. Upload updates over time for real history.
- Resource and activity-code views need those tables in the XER file.
- No login yet. Use demo data, not confidential data, on a public link.
- AI text restates calculated numbers and should be checked before it is shared.
