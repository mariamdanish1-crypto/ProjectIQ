"""
Primavera P6 Project Progress Dashboard (Streamlit)
Upload: Excel / CSV activities export, XER, or P6 XML.
No data is fabricated: panels whose source fields are absent are flagged.
Weighted progress: weight = Budgeted Units, else Original Duration.
Actual % = sum(weight * Physical % Complete) / sum(weight)
Planned % at data date = weighted baseline time-elapsed proportion.
"""
import io, re, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="P6 Project Progress Dashboard", layout="wide")

# ---------- column normalisation ----------
ALIASES = {
    "activity_id": ["activity id", "task_code", "id"],
    "activity_name": ["activity name", "task_name", "name"],
    "wbs": ["wbs", "wbs name", "wbs_code"],
    "sub_wbs": ["sub-wbs", "sub wbs"],
    "activity_code": ["activity code", "activity codes"],
    "discipline": ["discipline"],
    "resource": ["resource", "resource name", "resources"],
    "status": ["activity status", "status", "status_code"],
    "original_duration": ["original duration", "target_drtn_hr_cnt", "original_duration"],
    "remaining_duration": ["remaining duration", "remain_drtn_hr_cnt"],
    "baseline_start": ["baseline start", "bl start", "target_start_date"],
    "baseline_finish": ["baseline finish", "bl finish", "target_end_date"],
    "actual_start": ["actual start", "act_start_date"],
    "actual_finish": ["actual finish", "act_end_date"],
    "start": ["start", "early_start_date", "restart_date"],
    "finish": ["finish", "early_end_date", "reend_date"],
    "physical_pct": ["physical % complete", "physical percent complete", "phys_complete_pct"],
    "duration_pct": ["duration % complete", "duration percent complete"],
    "units_pct": ["units % complete", "units percent complete"],
    "budgeted_units": ["budgeted units", "budgeted labor units", "target_qty"],
    "actual_units": ["actual units", "actual labor units", "act_qty"],
    "remaining_units": ["remaining units", "remain_qty"],
    "total_float": ["total float", "total_float_hr_cnt"],
    "budgeted_cost": ["budgeted total cost", "target_cost"],
    "actual_cost": ["actual total cost", "act_cost"],
}

def normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    lower = {str(c).strip().lower(): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    for field, names in ALIASES.items():
        for n in names:
            if n in lower:
                out[field] = df[lower[n]]
                break
    for c in df.columns:  # keep everything else untouched
        if c not in out.columns:
            out[c] = df[c]
    return out

def to_num(s):
    return pd.to_numeric(pd.Series(s).astype(str).str.replace(r"[^0-9.\-]", "", regex=True),
                         errors="coerce") if s is not None else pd.Series(dtype=float)

def prepare(df: pd.DataFrame) -> pd.DataFrame:
    df = normalise(df)
    for c in ["baseline_start","baseline_finish","actual_start","actual_finish","start","finish"]:
        if c in df: df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in ["original_duration","remaining_duration","budgeted_units","actual_units",
              "remaining_units","total_float","budgeted_cost","actual_cost"]:
        if c in df: df[c] = to_num(df[c])
    # P6 stores durations/float in hours in XER/XML; convert if implausibly large
    for c in ["original_duration","remaining_duration","total_float"]:
        if c in df and df[c].abs().median() > 200:
            df[c] = df[c] / 8.0
    # progress metric: prefer Physical, then Duration, then Units
    df["pct_metric"] = "Unavailable"
    df["actual_pct"] = np.nan
    for col, label in [("physical_pct","Physical % Complete"),
                       ("duration_pct","Duration % Complete"),
                       ("units_pct","Units % Complete")]:
        if col in df and df[col].notna().any():
            v = to_num(df[col])
            if v.max() <= 1.5: v = v * 100
            df["actual_pct"], df["pct_metric"] = v, label
            break
    if df["actual_pct"].isna().all() and "status" in df:
        df["actual_pct"] = np.where(df["status"].astype(str).str.contains("Complete|TK_Complete", case=False), 100, 0)
        df["pct_metric"] = "Derived from Status (no % field in file)"
    # weight
    df["weight"] = np.nan; df["weight_basis"] = "Equal (no units/duration)"
    if "budgeted_units" in df and (df["budgeted_units"] > 0).any():
        df["weight"], df["weight_basis"] = df["budgeted_units"], "Budgeted Units"
    elif "original_duration" in df and (df["original_duration"] > 0).any():
        df["weight"], df["weight_basis"] = df["original_duration"], "Original Duration"
    df["weight"] = df["weight"].fillna(0)
    if df["weight"].sum() == 0: df["weight"] = 1.0
    # status buckets
    s = df.get("status", pd.Series("", index=df.index)).astype(str)
    df["status_bucket"] = np.select(
        [s.str.contains("Complete|TK_Complete", case=False) | (df["actual_pct"] >= 100),
         s.str.contains("Progress|TK_Active", case=False) | ((df["actual_pct"] > 0) & (df["actual_pct"] < 100))],
        ["Completed", "In Progress"], default="Not Started")
    df["forecast_finish"] = df.get("finish", df.get("baseline_finish"))
    df["finish_variance_days"] = (df["forecast_finish"] - df["baseline_finish"]).dt.days \
        if "baseline_finish" in df else np.nan
    df["delayed"] = df["finish_variance_days"] > 0
    df["critical"] = df["total_float"] <= 0 if "total_float" in df else False
    return df

def planned_pct(df, data_date):
    if "baseline_start" not in df or "baseline_finish" not in df:
        return pd.Series(np.nan, index=df.index)
    span = (df["baseline_finish"] - df["baseline_start"]).dt.total_seconds()
    elapsed = (pd.Timestamp(data_date) - df["baseline_start"]).dt.total_seconds()
    return (elapsed / span.replace(0, np.nan)).clip(0, 1) * 100

def weighted(df, pct_col):
    d = df.dropna(subset=[pct_col])
    return float((d["weight"] * d[pct_col]).sum() / d["weight"].sum()) if d["weight"].sum() else np.nan

def group_progress(df, by):
    if by not in df: return pd.DataFrame()
    rows = []
    for k, g in df.groupby(df[by].fillna("(blank)")):
        rows.append({by: k, "Activities": len(g),
                     "Planned %": weighted(g, "planned_pct"),
                     "Actual %": weighted(g, "actual_pct")})
    r = pd.DataFrame(rows)
    if len(r): r["Variance %"] = r["Actual %"] - r["Planned %"]
    return r.sort_values("Variance %")

# ---------- parsers ----------
def parse_xer(raw: bytes) -> pd.DataFrame:
    tables, cur, fields = {}, None, None
    for line in raw.decode("utf-8", "ignore").splitlines():
        p = line.split("\t")
        if p[0] == "%T": cur, fields = p[1], None; tables[cur] = []
        elif p[0] == "%F" and cur: fields = p[1:]
        elif p[0] == "%R" and cur and fields:
            tables[cur].append(dict(zip(fields, p[1:])))
    task = pd.DataFrame(tables.get("TASK", []))
    if task.empty: raise ValueError("No TASK table found in XER")
    wbs = pd.DataFrame(tables.get("PROJWBS", []))
    if len(wbs) and "wbs_id" in task:
        task = task.merge(wbs[["wbs_id","wbs_short_name"]], on="wbs_id", how="left") \
                   .rename(columns={"wbs_short_name": "wbs"})
    rsrc = pd.DataFrame(tables.get("TASKRSRC", []))
    if len(rsrc) and "task_id" in rsrc:
        agg = rsrc.groupby("task_id").agg(
            budgeted_units=("target_qty", lambda x: to_num(x).sum()),
            actual_units=("act_reg_qty", lambda x: to_num(x).sum())).reset_index()
        task = task.merge(agg, on="task_id", how="left")
    proj = pd.DataFrame(tables.get("PROJECT", []))
    if len(proj) and "last_recalc_date" in proj:
        st.session_state["data_date_hint"] = proj["last_recalc_date"].iloc[0]
    return task

def parse_xml(raw: bytes) -> pd.DataFrame:
    root = ET.fromstring(raw)
    ns = {"p": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}
    acts = root.findall(".//p:Activity", ns) if ns else root.findall(".//Activity")
    rows = [{re.sub(r"\{.*\}", "", ch.tag): ch.text for ch in a} for a in acts]
    if not rows: raise ValueError("No Activity elements found in XML")
    return pd.DataFrame(rows)

def load(upload) -> pd.DataFrame:
    name, raw = upload.name.lower(), upload.getvalue()
    if name.endswith(".xer"): df = parse_xer(raw)
    elif name.endswith(".xml"): df = parse_xml(raw)
    elif name.endswith(".csv"): df = pd.read_csv(io.BytesIO(raw))
    else: df = pd.read_excel(io.BytesIO(raw))
    return prepare(df)

# ---------- UI ----------
st.title("Primavera P6 Project Progress Dashboard")
up = st.file_uploader("Upload P6 export (Excel / CSV / XER / XML)", type=["xlsx","xls","csv","xer","xml"])
prev = st.file_uploader("Optional: previous-period file (period comparison)", type=["xlsx","xls","csv","xer","xml"])

if not up:
    st.info("Upload a P6 export to populate the dashboard. Nothing is shown until real data is loaded.")
    st.stop()

df = load(up)
hint = pd.to_datetime(st.session_state.get("data_date_hint"), errors="coerce")
data_date = st.sidebar.date_input("Data date", value=(hint.date() if pd.notna(hint) else datetime.today().date()))
df["planned_pct"] = planned_pct(df, data_date)

# filters
f = df.copy()
for col in ["wbs","sub_wbs","activity_code","discipline","resource","status_bucket"]:
    if col in f and f[col].notna().any():
        opts = sorted(f[col].dropna().astype(str).unique())
        sel = st.sidebar.multiselect(col.replace("_"," ").title(), opts)
        if sel: f = f[f[col].astype(str).isin(sel)]

planned, actual = weighted(f, "planned_pct"), weighted(f, "actual_pct")
st.caption(f"Progress metric: **{f['pct_metric'].iloc[0]}** | Weighting: **{f['weight_basis'].iloc[0]}** | Data date: **{data_date}**")

k = st.columns(6)
k[0].metric("Total Activities", len(f))
k[1].metric("Completed", (f.status_bucket=="Completed").sum())
k[2].metric("In Progress", (f.status_bucket=="In Progress").sum())
k[3].metric("Not Started", (f.status_bucket=="Not Started").sum())
k[4].metric("Planned %", f"{planned:.1f}%" if pd.notna(planned) else "n/a")
k[5].metric("Actual %", f"{actual:.1f}%" if pd.notna(actual) else "n/a",
            delta=f"{actual-planned:.1f}%" if pd.notna(actual) and pd.notna(planned) else None)
k = st.columns(6)
k[0].metric("Delayed", int(f.delayed.sum()))
k[1].metric("Critical (TF<=0)", int(f.critical.sum()) if "total_float" in f else "n/a")
k[2].metric("Budgeted Units", f"{f.get('budgeted_units', pd.Series(dtype=float)).sum():,.0f}")
k[3].metric("Actual Units", f"{f.get('actual_units', pd.Series(dtype=float)).sum():,.0f}")
if "baseline_finish" in f and "forecast_finish" in f:
    bf, ff = f.baseline_finish.max(), f.forecast_finish.max()
    k[4].metric("Baseline Finish", str(bf.date()) if pd.notna(bf) else "n/a")
    k[5].metric("Forecast Finish", str(ff.date()) if pd.notna(ff) else "n/a",
                delta=f"{(ff-bf).days} days" if pd.notna(bf) and pd.notna(ff) else None,
                delta_color="inverse")

tabs = st.tabs(["Executive","Progress","Critical & Forecast","EVM","Look-Ahead",
                "Schedule Health","Resources","Validation","Download"])

with tabs[0]:
    st.subheader("Executive Summary")
    rag = "🔴 Behind" if pd.notna(actual) and pd.notna(planned) and actual < planned - 2 else \
          "🟠 Watch" if pd.notna(actual) and pd.notna(planned) and actual < planned else "🟢 On / ahead"
    st.write(f"**Status:** {rag}  |  **Schedule variance:** {actual-planned:.1f}% " if pd.notna(actual) else "Progress % unavailable in file.")
    cols = [c for c in ["activity_id","activity_name","wbs","finish_variance_days","total_float","actual_pct"] if c in f]
    st.write("**Top delayed activities**"); st.dataframe(f.sort_values("finish_variance_days", ascending=False)[cols].head(5), use_container_width=True)
    st.write("**Top critical activities**")
    st.dataframe(f[f.critical].sort_values("total_float")[cols].head(5) if "total_float" in f else "Total Float not in file.", use_container_width=True)

with tabs[1]:
    for by in ["wbs","sub_wbs","activity_code","discipline","resource"]:
        g = group_progress(f, by)
        if len(g):
            st.subheader(f"{by.replace('_',' ').title()}-wise Progress")
            st.dataframe(g, use_container_width=True)
            st.plotly_chart(px.bar(g, x=by, y=["Planned %","Actual %"], barmode="group"), use_container_width=True)
    # S-curve from baseline spread vs actual finish
    if "baseline_finish" in f:
        months = pd.date_range(f.baseline_start.min(), f.baseline_finish.max(), freq="ME")
        curve = pd.DataFrame({"Month": months,
            "Planned %": [weighted(f.assign(p=planned_pct(f, m)), "p") for m in months]})
        done = f[f.status_bucket=="Completed"]
        curve["Actual %"] = [weighted(f.assign(p=np.where(f.index.isin(done[done.actual_finish<=m].index),100,0)), "p")
                             if "actual_finish" in f else np.nan for m in months]
        st.subheader("S-Curve"); st.plotly_chart(px.line(curve, x="Month", y=["Planned %","Actual %"], markers=True), use_container_width=True)
    st.plotly_chart(px.pie(f, names="status_bucket", hole=.45, title="Activity Status"), use_container_width=True)

with tabs[2]:
    if "total_float" not in f:
        st.warning("Total Float not in file — critical / near-critical analysis unavailable. Include Total Float in the export.")
    else:
        for label, sub in [("Critical (TF <= 0)", f[f.total_float<=0]),
                           ("Near-critical 1-10d", f[(f.total_float>0)&(f.total_float<=10)]),
                           ("Near-critical 11-20d", f[(f.total_float>10)&(f.total_float<=20)])]:
            st.subheader(label); st.dataframe(sub.sort_values("total_float"), use_container_width=True)
    st.subheader("Delayed Activities")
    st.dataframe(f[f.delayed].sort_values("finish_variance_days", ascending=False), use_container_width=True)
    if prev:
        p = load(prev)
        if "total_float" in p and "activity_id" in f:
            merged = f.merge(p[["activity_id","total_float"]], on="activity_id", suffixes=("","_prev"))
            merged["float_erosion"] = merged.total_float - merged.total_float_prev
            st.subheader("Float Erosion vs Previous Period")
            st.dataframe(merged.sort_values("float_erosion").head(20), use_container_width=True)

with tabs[3]:
    basis = "cost" if "budgeted_cost" in f and f.budgeted_cost.sum() else "units"
    bac = f.get(f"budgeted_{basis}", pd.Series(dtype=float)).sum()
    ac = f.get(f"actual_{basis}", pd.Series(dtype=float)).sum()
    if bac:
        pv, ev = bac*planned/100, bac*actual/100
        c = st.columns(4)
        c[0].metric(f"PV ({basis})", f"{pv:,.0f}"); c[1].metric("EV", f"{ev:,.0f}")
        c[2].metric("AC", f"{ac:,.0f}"); c[3].metric("BAC", f"{bac:,.0f}")
        c = st.columns(4)
        c[0].metric("SPI", f"{ev/pv:.2f}" if pv else "n/a")
        c[1].metric("CPI", f"{ev/ac:.2f}" if ac else "n/a")
        c[2].metric("TCPI", f"{(bac-ev)/(bac-ac):.2f}" if bac!=ac else "n/a")
        c[3].metric("EAC", f"{bac/(ev/ac):,.0f}" if ac and ev else "n/a")
    else:
        st.warning("No budgeted cost/units in file — EVM unavailable.")

with tabs[4]:
    dd = pd.Timestamp(data_date)
    for weeks in [2,4,6]:
        end = dd + timedelta(weeks=weeks)
        st.subheader(f"{weeks}-Week Look-Ahead (to {end.date()})")
        mask = ((f.get("start", pd.Series(pd.NaT,index=f.index))>=dd) & (f.get("start", pd.Series(pd.NaT,index=f.index))<=end)) | \
               ((f.get("finish", pd.Series(pd.NaT,index=f.index))>=dd) & (f.get("finish", pd.Series(pd.NaT,index=f.index))<=end))
        st.dataframe(f[mask], use_container_width=True)
    if "baseline_start" in f:
        missed = f[(f.baseline_start<=dd) & (f.status_bucket=="Not Started")]
        st.subheader(f"Missed Starts ({len(missed)})"); st.dataframe(missed, use_container_width=True)

with tabs[5]:
    checks = {}
    n = max(len(f),1)
    if "total_float" in f: checks["High float >44d %"] = (f.total_float>44).mean()*100
    if "original_duration" in f: checks["High duration >44d %"] = (f.original_duration>44).mean()*100
    if "resource" in f: checks["Missing resource %"] = f.resource.isna().mean()*100
    if "actual_start" in f: checks["Actual dates after data date"] = int((f.actual_start>pd.Timestamp(data_date)).sum())
    checks["Missing WBS %"] = f.wbs.isna().mean()*100 if "wbs" in f else np.nan
    st.dataframe(pd.DataFrame(checks.items(), columns=["Check","Value"]), use_container_width=True)
    st.caption("Logic checks (missing predecessors, leads/lags, relationship types) need TASKPRED from XER — extend parse_xer() to enable.")

with tabs[6]:
    g = group_progress(f, "resource")
    if len(g): st.dataframe(g, use_container_width=True)
    else: st.warning("No resource field in file. Export resource assignments or use XER.")
    if "budgeted_units" in f and "actual_units" in f and f.actual_units.sum():
        st.metric("Productivity (earned/actual units)",
                  f"{(f.weight*f.actual_pct/100).sum()/f.actual_units.sum():.2f}")

with tabs[7]:
    st.write("**Fields detected:**", ", ".join(map(str, df.columns)))
    st.write("**Duplicate Activity IDs:**", int(df.duplicated("activity_id").sum()) if "activity_id" in df else "n/a")
    st.dataframe(df.isna().sum().rename("Missing values"), use_container_width=True)

with tabs[8]:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        f.to_excel(xl, sheet_name="Activities", index=False)
        for by in ["wbs","activity_code","discipline","resource"]:
            g = group_progress(f, by)
            if len(g): g.to_excel(xl, sheet_name=f"{by}_progress"[:31], index=False)
        f[f.delayed].to_excel(xl, sheet_name="Delayed", index=False)
        if "total_float" in f: f[f.critical].to_excel(xl, sheet_name="Critical", index=False)
    st.download_button("Download Excel report", buf.getvalue(),
                       "p6_progress_report.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
