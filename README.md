# P6 Progress Dashboard

Streamlit dashboard for Primavera P6 exports (Excel, CSV, XER, XML) with:

- **Responsive layout** and a cleaner look (KPI cards, RAG status, consistent chart colours)
- **History**: every upload can be saved as a *snapshot*; trend, compare, activity history, portfolio of all projects
- **AI assistant** (Groq): executive summary and chat about the loaded schedule
- Honest by design: panels whose data is missing in the file are flagged, never faked

## 1. Run it on your computer

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python make_sample_data.py      # optional: makes two sample Excel files to test with
streamlit run app.py
```

Without any setup, history is saved in a local file `p6_history.db` (SQLite) and the AI page asks for a key.

## 2. Add your Groq key (AI features)

1. Create a key at <https://console.groq.com/keys>.
2. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste the key into `GROQ_API_KEY`.
3. Restart the app. Open the **AI Assistant** page.

The free tier has per-minute token limits. If you see a rate-limit message, switch to `llama-3.1-8b-instant` in the Model box.
Only a small summary (headline numbers, worst groups, top delayed/critical activities) is sent to Groq, never the full file.
Activity *names* are not sent unless you switch that on. Click "See exactly what is sent" to check.

## 3. Add Supabase (history that survives restarts)

1. Create a project at <https://supabase.com>.
2. SQL Editor: paste and run `schema.sql` (recommended; it also turns on Row Level Security).
3. Project Settings > Database > Connection string > **Session pooler**. Copy it.
4. Put it in `secrets.toml` as `DATABASE_URL`. Replace `[YOUR-PASSWORD]` with your database password.
5. Restart. The sidebar will say *History: Supabase / Postgres*.

Notes: free Supabase projects pause after a period of inactivity (restore them with one click in the dashboard).
The password is stored only in `secrets.toml`; never commit that file.

## 4. Deploy on Streamlit Community Cloud

1. Push this folder to a **private** GitHub repo (`.gitignore` already keeps your secrets out).
2. On <https://share.streamlit.io> create an app from the repo, main file `app.py`.
3. App settings > Secrets: paste the contents of your `secrets.toml`.
4. Set `APP_PASSWORD` so only people with the password can open it. Schedule and cost data is confidential.

## 5. How to use

1. Upload a P6 export. Check the **Data date** (XER and XML supply it; Excel/CSV do not, so set it).
2. Check the **Project name**, then press **Save to history**. Do this for each reporting period.
3. Pages: **Overview**, **Progress** (group-wise and S-curve), **Schedule** (critical, delayed, look-ahead, health, change since last snapshot), **Cost & Resources** (EVM), **History**, **AI Assistant**, **Data**.
4. Sidebar > *Saved snapshot* opens any past period without re-uploading.

## What is calculated

- **Actual %** = sum(weight × % complete) / sum(weight). Weight = Budgeted Units, else Original Duration, else equal.
- **% complete type**: Physical, else Duration, else Units. XER files use each activity's own P6 type. Falls back to status only if the file has no % field.
- **Planned %** = linear time-elapsed between baseline start and finish at the data date (an approximation; milestones are 0 or 100).
- Planned and Actual are always compared **on the same activities**.
- Level-of-effort and WBS-summary activities are excluded. "Delayed" and "Critical" count only open (not completed) activities.
- XER durations and float are converted to days using each activity's calendar.
- **EVM** uses cost if present, else units (then CPI is shown as "Productivity").

## Known limits

- Baseline: XER "target" dates are used as the baseline. If your P6 project has a separate assigned baseline, export it into the Baseline columns (Excel).
- For activities with several resources, only the main resource (largest budget) is used for resource-wise progress.
- Logic checks (open ends, lags, relationship types) need the XER `TASKPRED` table and are not included yet.
- Comparing snapshots relies on stable Activity IDs. Save a note in *Baseline label* when the schedule is re-baselined.
