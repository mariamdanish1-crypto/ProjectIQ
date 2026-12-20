# ProjectIQ

**Upload a Primavera P6 schedule and see, in seconds, where the project was planned to be, where it is, and where it is going.**

ProjectIQ is a project controls app. It reads a schedule export, calculates progress and delays, draws the charts a project manager needs, and uses AI to explain the numbers in plain English.

## What it does

**Portfolio**
- Totals for ongoing, completed and not-started projects
- Project register and status chart
- Flags projects with late or critical activities

**Project Repository**
- Register, edit and delete projects (ID, name, category, owner, department, manager, status, stage, budget, scope)

**Progress Monitoring**
- Upload a schedule file: Primavera P6 `.xer` or Microsoft Project `.xml`
- Every upload is stored as a version, so project history is kept
- Calculated automatically: weighted actual progress, planned progress, progress variance, forecast finish, baseline finish, finish slip in days
- Charts: S-curve (baseline, actual, forecast), progress gauge, activity status, most overdue activities, open activities finishing per month
- Late and critical activity lists, full activity table, CSV download
- Compare two schedule updates of the same project

**AI (Groq)**
- AI project summary in plain English
- Ask your schedule: type a question and get an answer from the uploaded data
- The AI only receives numbers calculated from the schedule file. It is told not to invent causes, costs or risks.

**Reports and records**
- One-page PDF report per project
- Excel portfolio report
- Risk and issue register
- Lessons learned database, linked to projects

## Technology

- Streamlit (app and screens)
- Supabase / PostgreSQL (permanent storage)
- Groq API (AI summary and questions)
- Plotly (charts), ReportLab (PDF), pandas (calculations)

## Run it yourself

1. Install the requirements:
   ```
   pip install -r requirements.txt
   ```
2. In Supabase, open the SQL Editor and run `supabase_setup.sql` to create the tables.
3. Create the file `.streamlit/secrets.toml` with your keys (never upload this file to GitHub):
   ```
   SUPABASE_URL = "https://your-project-id.supabase.co"
   SUPABASE_KEY = "your-supabase-publishable-key"
   GROQ_API_KEY = "your-groq-key"
   ```
   On Streamlit Cloud, paste the same three lines in the app's **Settings → Secrets**.
4. Start the app:
   ```
   streamlit run app.py
   ```

## How to use it

1. **Project Repository:** save a project with a new Project ID.
2. **Progress Monitoring:** choose the project, upload the `.xer` or `.xml` file, set the schedule data date, click **Analyse & save schedule**.
3. Read the numbers and charts, click **Generate AI summary**, ask questions, download the PDF.
4. Upload a later update of the same project and use **Compare two schedule updates**.

## Known limits

- Accepts only `.xer` and `.xml` files (no PDF, Excel or native `.mpp` yet).
- No login yet. Use demo data, not confidential data, on a public link.
- The actual-progress line before the data date is estimated from activity start and finish dates, because a schedule file only stores the current progress.
- AI-written text restates the calculated numbers and should be checked before it is shared.

## Project files

| File | Purpose |
|---|---|
| `app.py` | Screens and navigation |
| `projectiq/database.py` | Supabase storage |
| `projectiq/parsers.py` | Reads XER and XML files |
| `projectiq/analytics.py` | Progress, late and critical calculations |
| `projectiq/charts.py` | S-curve and other charts |
| `projectiq/ai.py` | Groq summary and questions |
| `projectiq/compare.py` | Compare two updates |
| `projectiq/pdf_report.py` | One-page PDF report |
| `projectiq/reports.py` | Excel report |
| `projectiq/ui.py` | Colors and layout (CSS) |
| `supabase_setup.sql` | Creates the database tables |
