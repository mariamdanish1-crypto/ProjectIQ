# P6-Project
# Primavera P6 Project Progress Dashboard

Interactive Streamlit dashboard for Primavera P6 exports. Upload Excel/CSV, XER, or P6 XML — no project data is hard-coded or fabricated; panels whose source fields are missing are flagged as unavailable.

## Features
- Executive KPIs, RAG, forecast vs baseline finish
- Weighted progress (Budgeted Units, else Original Duration) — never a simple average
- WBS / Sub-WBS / Activity Code / Discipline / Resource progress, S-curve, status doughnut
- Critical (TF<=0) and near-critical (1-10d, 11-20d), delayed activities, float erosion vs previous period
- EVM: PV, EV, AC, SPI, CPI, TCPI, EAC (cost if present, else units, labelled)
- 2/4/6-week look-ahead, missed starts
- Schedule health checks, validation report, Excel download
- Sidebar filters: WBS, Sub-WBS, Activity Code, Discipline, Resource, Status

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy free
Push to GitHub, then deploy on Streamlit Community Cloud (share.streamlit.io) pointing at `app.py`.

## P6 export tips
Excel: include Activity ID/Name, WBS, Activity Codes, Resources, Original/Remaining Duration, Baseline Start/Finish, Actual Start/Finish, Physical % Complete, Budgeted/Actual Units, Total Float, Activity Status.
XER/XML populate the most panels. Set the data date in the sidebar (auto-read from XER PROJECT.last_recalc_date when present).

## Formulas
- Actual % = SUM(weight x Physical % Complete) / SUM(weight)
- Planned % = weighted baseline time-elapsed proportion at data date
- Weight = Budgeted Units, else Original Duration
