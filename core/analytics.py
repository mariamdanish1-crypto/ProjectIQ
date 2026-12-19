import pandas as pd
from datetime import date

def _date_series(s):
    return pd.to_datetime(s, errors="coerce")

def enrich_activities(df, data_date=None):
    if df.empty: return df.copy()
    x=df.copy()
    for c in ["start","finish","actual_start","actual_finish","baseline_start","baseline_finish"]:
        if c not in x: x[c]=None
        x[c+"_dt"]=_date_series(x[c])
    if "physical_pct" not in x: x["physical_pct"]=None
    if "duration_pct" not in x: x["duration_pct"]=None
    x["actual_pct"]=pd.to_numeric(x["physical_pct"],errors="coerce").combine_first(pd.to_numeric(x["duration_pct"],errors="coerce"))
    x["progress_basis"]=x.apply(lambda r:"Physical" if pd.notna(pd.to_numeric(r.get("physical_pct"),errors="coerce")) else ("Duration" if pd.notna(pd.to_numeric(r.get("duration_pct"),errors="coerce")) else "Unavailable"),axis=1)
    if "original_duration" not in x: x["original_duration"]=None
    x["weight"]=pd.to_numeric(x["original_duration"],errors="coerce").fillna(0)
    if x["weight"].sum()<=0: x["weight"]=1.0
    x["planned_pct"]=None
    if data_date:
        dd=pd.to_datetime(data_date,errors="coerce")
        if pd.notna(dd):
            bs=x["baseline_start_dt"]; bf=x["baseline_finish_dt"]
            valid=bs.notna() & bf.notna() & (bf>=bs)
            span=(bf-bs).dt.total_seconds().div(86400).replace(0,1)
            elapsed=(dd-bs).dt.total_seconds().div(86400)
            calc=(elapsed/span*100).clip(0,100)
            x.loc[valid,"planned_pct"]=calc[valid]
            x.loc[valid & (dd<bs),"planned_pct"]=0
    dd=pd.to_datetime(data_date,errors="coerce") if data_date else pd.NaT
    x["is_late"]=False
    if pd.notna(dd):
        x["is_late"]=x["finish_dt"].notna() & (x["finish_dt"]<dd) & (pd.to_numeric(x["actual_pct"],errors="coerce").fillna(0)<100)
    x["is_critical"]=x.get("is_critical",False)
    x["is_critical"]=x["is_critical"].fillna(False).astype(bool)
    return x

def _weighted(series,weights):
    s=pd.to_numeric(series,errors="coerce"); w=pd.to_numeric(weights,errors="coerce")
    valid=s.notna() & w.notna() & (w>0)
    if not valid.any(): return None
    return float((s[valid]*w[valid]).sum()/w[valid].sum())

def project_metrics(df,data_date=None):
    actual=_weighted(df["actual_pct"],df["weight"]) if "actual_pct" in df else None
    planned=_weighted(df["planned_pct"],df["weight"]) if "planned_pct" in df else None
    basis="Physical" if "progress_basis" in df and (df["progress_basis"]=="Physical").any() else "Duration"
    forecast=None
    if "finish_dt" in df and "actual_pct" in df:
        remaining=df[pd.to_numeric(df["actual_pct"],errors="coerce").fillna(0)<100]["finish_dt"].dropna()
        if not remaining.empty: forecast=remaining.max().date().isoformat()
    return {"actual_progress":actual,"planned_progress":planned,
            "progress_variance":actual-planned if actual is not None and planned is not None else None,
            "progress_basis":basis if actual is not None else "Unavailable",
            "forecast_finish":forecast}

def portfolio_frame():
    from .database import list_projects
    return pd.DataFrame([{"project_id":p["project_id"],"project_name":p["project_name"],"category":p["category"],"department":p["department"],"status":p["status"],"manager":p["manager"]} for p in list_projects()])
