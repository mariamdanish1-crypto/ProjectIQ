from io import BytesIO
import pandas as pd
from .database import list_projects, list_risks, list_lessons, upload_history, load_activities

def build_excel_report():
    output=BytesIO()
    with pd.ExcelWriter(output,engine="openpyxl") as writer:
        pd.DataFrame(list_projects()).to_excel(writer,index=False,sheet_name="Projects")
        pd.DataFrame(upload_history()).to_excel(writer,index=False,sheet_name="Schedule History")
        pd.DataFrame(list_risks()).to_excel(writer,index=False,sheet_name="Risks & Issues")
        pd.DataFrame(list_lessons()).to_excel(writer,index=False,sheet_name="Lessons Learned")
        for p in list_projects():
            df=load_activities(p["project_id"])
            if not df.empty:
                safe="".join(ch for ch in p["project_id"] if ch.isalnum())[:20] or "Project"
                df.to_excel(writer,index=False,sheet_name=f"Act_{safe}"[:31])
    output.seek(0)
    return output.getvalue()
