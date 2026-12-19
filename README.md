# ProjectIQ — Integrated Project Intelligence & Controls Platform

A modular Streamlit starter platform for project repository management, portfolio visibility, schedule imports, progress analysis, risk/issues, lessons learned and Excel reporting.

## 1. Features in this starter

- Permanent project register keyed by a unique Project ID.
- SQLite database with project records, schedule upload versions, parsed activities, risks and lessons.
- Original uploaded schedule bytes retained in the database for traceability.
- Primavera P6 **XER** import (common TASK and PROJWBS fields).
- Microsoft Project **XML / MSPDI** import.
- Latest schedule activity register and CSV export.
- Weighted progress calculation using original/target activity duration where available.
- Physical % complete preferred; duration % complete used as fallback.
- Planned progress calculated only when baseline dates exist.
- Late activity flags and source-based criticality indicators.
- Excel workbook export for project register, upload history, risks, lessons and latest activity lists.
- Premium dark technology-inspired dashboard theme.

## 2. Run locally

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

## 3. Deploy on Streamlit Community Cloud

1. Create a GitHub repository and upload all files in this folder.
2. In Streamlit Community Cloud, choose **New app**.
3. Select your repository, branch and `app.py`.
4. Deploy.

**Important persistence warning:** Streamlit Community Cloud local disk is not a permanent database. The SQLite database may be lost when the app is restarted/redeployed. For production or shared organizational use, migrate the database to managed PostgreSQL (for example Supabase) and use object storage for original files/backups. Do not rely on local SQLite as the only copy of project records.

## 4. Schedule file requirements

### Primavera P6
Export a P6 **XER** file from Primavera P6. This parser currently maps common fields from TASK and PROJWBS tables. P6 XML is not supported in this starter.

### Microsoft Project
Save/export the schedule as **XML** (Microsoft Project XML / MSPDI). Native `.mpp` files are not parsed directly; export to XML first.

## 5. Calculation methodology and limitations

### Actual progress
- Uses Physical % Complete if present for an activity.
- Otherwise uses Duration % Complete.
- Weights activity percentages by original/target duration when available.
- If no positive duration weights exist, equal weights are used and should be treated as a fallback, not an earned-value metric.
- Summary/WBS tasks may be included in some exports. Review the imported activity list and exclude summary rows before relying on overall progress. A production parser should identify and remove summary tasks and prevent double counting.

### Planned progress
- Linear time-phased calculation between baseline start and baseline finish, evaluated at the selected data date.
- Weighted by original/target duration.
- This is a simple planned-progress proxy, not a P6 time-phased baseline spread or resource/cost-loaded planned value curve.
- P6 XER target dates are mapped as baseline date proxies in this starter. Verify that target dates correspond to the approved baseline in your export/configuration.

### Forecast finish
- The displayed date is the latest current finish date among activities not recorded as 100% complete.
- It is a schedule-date indicator, **not** a logic-driven CPM forecast.
- No automatic duration recalculation, calendars, constraints, relationship network, lag, resource levelling or longest-path recalculation is performed.

### Criticality and delays
- Late activity means current finish date is earlier than the data date while reported progress is below 100%.
- Criticality uses the imported critical flag or non-positive total float where available.
- Near-critical thresholds are not configured in this starter.

### Not yet implemented
- Full P6/MS Project predecessor network and CPM/longest-path calculation.
- Full resource assignments and resource consumption analysis.
- Earned Value (PV, EV, AC), CPI/SPI and cost forecasting.
- P6 XML and direct MPP binary parsing.
- Automated document OCR/AI extraction and source-cited lesson mining.
- Similarity-based recurring issue detection with human validation.
- User authentication, roles, audit trail, multi-user concurrency and automated backups.
- PostgreSQL/object storage production persistence.

The application deliberately avoids inventing missing data or automatically labelling issues as recurring.

## 6. Suggested production architecture

- Streamlit presentation layer.
- PostgreSQL database for durable records and audit history.
- Object storage for source schedules, reports and closeout documents.
- Separate parsers for P6 XER, P6 XML and MS Project XML.
- Canonical activity model with source-system metadata.
- Versioned schedule snapshots and calculation-run records.
- Calculation engine with documented methodology and test cases.
- Evidence-linked lessons and recommendations with human approval.
- Role-based access, backups, retention policy and audit log.

## 7. Repository structure

```text
ProjectIQ/
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
└── projectiq/
    ├── __init__.py
    ├── analytics.py
    ├── database.py
    ├── parsers.py
    ├── reports.py
    └── ui.py
```
