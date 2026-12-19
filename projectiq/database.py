import sqlite3, json
from datetime import datetime
import pandas as pd
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "projectiq.db"

def conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS projects(
          project_id TEXT PRIMARY KEY, project_name TEXT NOT NULL, category TEXT, owner TEXT,
          department TEXT, manager TEXT, status TEXT, stage TEXT, budget REAL, scope TEXT,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS uploads(
          upload_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL,
          filename TEXT, source_type TEXT, file_blob BLOB, data_date TEXT, note TEXT,
          metadata TEXT, uploaded_at TEXT NOT NULL,
          FOREIGN KEY(project_id) REFERENCES projects(project_id));
        CREATE TABLE IF NOT EXISTS activities(
          row_id INTEGER PRIMARY KEY AUTOINCREMENT, upload_id INTEGER NOT NULL, project_id TEXT NOT NULL,
          activity_id TEXT, wbs TEXT, activity_name TEXT, status TEXT, start TEXT, finish TEXT,
          actual_start TEXT, actual_finish TEXT, baseline_start TEXT, baseline_finish TEXT,
          original_duration REAL, remaining_duration REAL, duration_pct REAL, physical_pct REAL,
          planned_pct REAL, total_float_days REAL, is_critical INTEGER, resource_name TEXT,
          raw_json TEXT, FOREIGN KEY(upload_id) REFERENCES uploads(upload_id));
        CREATE TABLE IF NOT EXISTS risks(
          risk_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, title TEXT, description TEXT,
          kind TEXT, impact TEXT, probability TEXT, owner TEXT, mitigation TEXT, target_date TEXT,
          status TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS lessons(
          lesson_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, category TEXT, issue TEXT,
          root_cause TEXT, impact TEXT, corrective_action TEXT, recommendation TEXT, evidence TEXT,
          created_at TEXT);
        """)
        c.commit()

def save_project(pid,name,category,owner,dept,manager,status,stage,budget,scope):
    now=datetime.utcnow().isoformat(timespec="seconds")
    with conn() as c:
        c.execute("""INSERT INTO projects VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(project_id) DO UPDATE SET project_name=excluded.project_name,category=excluded.category,
        owner=excluded.owner,department=excluded.department,manager=excluded.manager,status=excluded.status,
        stage=excluded.stage,budget=excluded.budget,scope=excluded.scope,updated_at=excluded.updated_at""",
        (pid,name,category,owner,dept,manager,status,stage,budget,scope,now,now))
        c.commit()

def list_projects():
    with conn() as c: return [dict(x) for x in c.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()]

def get_project(pid):
    with conn() as c:
        r=c.execute("SELECT * FROM projects WHERE project_id=?",(pid,)).fetchone()
        return dict(r) if r else None

def save_upload(pid,filename,blob,data_date,note,meta,df):
    with conn() as c:
        cur=c.execute("INSERT INTO uploads(project_id,filename,source_type,file_blob,data_date,note,metadata,uploaded_at) VALUES(?,?,?,?,?,?,?,?)",
          (pid,filename,meta.get("source_type"),sqlite3.Binary(blob),data_date,note,json.dumps(meta),datetime.utcnow().isoformat(timespec="seconds")))
        uid=cur.lastrowid
        for _,r in df.iterrows():
            values=[]
            for k in ["activity_id","wbs","activity_name","status","start","finish","actual_start","actual_finish","baseline_start","baseline_finish","original_duration","remaining_duration","duration_pct","physical_pct","planned_pct","total_float_days","is_critical","resource_name"]:
                v=r.get(k)
                if pd.isna(v): v=None
                if k=="is_critical" and v is not None: v=int(bool(v))
                values.append(v)
            c.execute("""INSERT INTO activities(upload_id,project_id,activity_id,wbs,activity_name,status,start,finish,actual_start,actual_finish,baseline_start,baseline_finish,original_duration,remaining_duration,duration_pct,physical_pct,planned_pct,total_float_days,is_critical,resource_name,raw_json)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (uid,pid,*values,json.dumps(r.to_dict(),default=str)))
        c.commit()
    return uid

def latest_upload(pid):
    with conn() as c:
        r=c.execute("SELECT upload_id,filename,source_type,data_date,note,uploaded_at FROM uploads WHERE project_id=? ORDER BY upload_id DESC LIMIT 1",(pid,)).fetchone()
        return dict(r) if r else None

def load_activities(pid,uid=None):
    with conn() as c:
        if uid is None:
            r=c.execute("SELECT upload_id FROM uploads WHERE project_id=? ORDER BY upload_id DESC LIMIT 1",(pid,)).fetchone()
            if not r: return pd.DataFrame()
            uid=r["upload_id"]
        rows=c.execute("SELECT * FROM activities WHERE project_id=? AND upload_id=?",(pid,uid)).fetchall()
    if not rows: return pd.DataFrame()
    df=pd.DataFrame([dict(x) for x in rows])
    if "raw_json" in df:
        raw=df["raw_json"].apply(lambda x: json.loads(x) if x else {})
        extras=pd.json_normalize(raw)
        for col in extras:
            if col not in df: df[col]=extras[col]
    return df

def add_risk(pid,title,desc,kind,impact,prob,owner,mitigation,due,status):
    with conn() as c:
        c.execute("INSERT INTO risks(project_id,title,description,kind,impact,probability,owner,mitigation,target_date,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (pid,title,desc,kind,impact,prob,owner,mitigation,due,status,datetime.utcnow().isoformat(timespec="seconds")))
        c.commit()

def list_risks():
    with conn() as c: return [dict(x) for x in c.execute("SELECT r.*,p.project_name FROM risks r LEFT JOIN projects p ON p.project_id=r.project_id ORDER BY r.risk_id DESC").fetchall()]

def add_lesson(pid,category,issue,cause,impact,action,recommendation,evidence):
    with conn() as c:
        c.execute("INSERT INTO lessons(project_id,category,issue,root_cause,impact,corrective_action,recommendation,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (pid,category,issue,cause,impact,action,recommendation,evidence,datetime.utcnow().isoformat(timespec="seconds")))
        c.commit()

def list_lessons():
    with conn() as c: return [dict(x) for x in c.execute("SELECT l.*,p.project_name FROM lessons l LEFT JOIN projects p ON p.project_id=l.project_id ORDER BY l.lesson_id DESC").fetchall()]

def portfolio_summary():
    ps=list_projects()
    statuses=[(p.get("status") or "").lower() for p in ps]
    return {"total":len(ps),"ongoing":sum(x=="ongoing" for x in statuses),
            "completed":sum(x=="completed" for x in statuses),
            "not_started":sum(x=="not started" for x in statuses)}

def portfolio_frame():
    return pd.DataFrame([{"project_id":p["project_id"],"project_name":p["project_name"],"category":p["category"],"department":p["department"],"status":p["status"],"manager":p["manager"]} for p in list_projects()])

def upload_history():
    with conn() as c: return [dict(x) for x in c.execute("SELECT upload_id,project_id,filename,source_type,data_date,note,uploaded_at FROM uploads ORDER BY upload_id DESC").fetchall()]
