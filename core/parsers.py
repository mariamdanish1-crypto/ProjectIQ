"""Readers for Primavera P6 exports (Excel / CSV / XER / XML) -> one clean activity table.

Nothing is invented: if a field is not in the file, the column simply does not exist
and the dashboard flags the panels that need it.
"""
import io
import re
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd

# canonical field -> other names it can appear under (all lower-case).
# The canonical name itself is always tried first.
ALIASES = {
    "activity_id": ["activity id", "task_code", "id"],
    "activity_name": ["activity name", "task_name", "name"],
    "task_type": ["activity type", "task_type", "type"],
    "wbs": ["wbs", "wbs name", "wbs_code", "wbscode"],
    "sub_wbs": ["sub-wbs", "sub wbs"],
    "activity_code": ["activity code", "activity codes"],
    "discipline": ["discipline"],
    "resource": ["resource", "resource name", "resources"],
    "status": ["activity status", "status", "status_code"],
    "complete_pct_type": ["complete_pct_type", "% complete type", "percent complete type"],
    "original_duration": ["original duration", "target_drtn_hr_cnt", "plannedduration"],
    "remaining_duration": ["remaining duration", "remain_drtn_hr_cnt", "remainingduration"],
    "baseline_start": ["baseline start", "bl start", "target_start_date", "baselinestartdate", "plannedstartdate"],
    "baseline_finish": ["baseline finish", "bl finish", "target_end_date", "baselinefinishdate", "plannedfinishdate"],
    "actual_start": ["actual start", "act_start_date", "actualstartdate"],
    "actual_finish": ["actual finish", "act_end_date", "actualfinishdate"],
    "start": ["start", "early_start_date", "startdate", "remainingearlystartdate"],
    "finish": ["finish", "early_end_date", "finishdate", "remainingearlyfinishdate"],
    "physical_pct": ["physical % complete", "physical percent complete", "phys_complete_pct", "physicalpercentcomplete"],
    "duration_pct": ["duration % complete", "duration percent complete", "durationpercentcomplete"],
    "units_pct": ["units % complete", "units percent complete", "unitspercentcomplete"],
    "budgeted_units": ["budgeted units", "budgeted labor units", "target_qty", "plannedlaborunits"],
    "actual_units": ["actual units", "actual labor units", "act_qty", "actuallaborunits"],
    "remaining_units": ["remaining units", "remain_qty", "remaininglaborunits"],
    "total_float": ["total float", "total_float_hr_cnt", "totalfloat"],
    "budgeted_cost": ["budgeted total cost", "target_cost", "plannedtotalcost"],
    "actual_cost": ["actual total cost", "act_cost", "actualtotalcost"],
}

DATE_COLS = ["baseline_start", "baseline_finish", "actual_start", "actual_finish", "start", "finish"]
NUM_COLS = ["original_duration", "remaining_duration", "total_float", "budgeted_units",
            "actual_units", "remaining_units", "budgeted_cost", "actual_cost"]
DUR_COLS = ["original_duration", "remaining_duration", "total_float"]
PCT_SOURCES = [("physical_pct", "Physical % Complete", "CP_Phys"),
               ("duration_pct", "Duration % Complete", "CP_Drtn"),
               ("units_pct", "Units % Complete", "CP_Units")]


def to_num(s):
    s = pd.Series(s)
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float)
    return pd.to_numeric(s.astype(str).str.replace(r"[^0-9.\-]", "", regex=True), errors="coerce")


def _col(df, name, default=np.nan):
    return df[name] if name in df else pd.Series(default, index=df.index)


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    lower = {str(c).strip().lower(): c for c in df.columns}
    out, used = {}, set()
    for field, names in ALIASES.items():
        for n in [field] + names:
            if n in lower and lower[n] not in used:
                out[field] = df[lower[n]]
                used.add(lower[n])
                break
    res = pd.DataFrame(out, index=df.index)
    for c in df.columns:  # keep unused source columns, untouched
        if c not in used and c not in res.columns:
            res[c] = df[c]
    return res


def _scale_pct(v, mode):
    v = to_num(v)
    if mode == "yes":
        return v * 100
    if mode == "auto" and v.max() <= 1.0 and ((v > 0) & (v < 1)).any():
        return v * 100
    return v


def add_flags(df: pd.DataFrame) -> pd.DataFrame:
    """Columns that depend only on the activity table (not on the data date)."""
    done = df["status_bucket"].eq("Completed")
    bf = _col(df, "baseline_finish", pd.NaT)
    df["finish_variance_days"] = (df["forecast_finish"] - bf).dt.days
    df["delayed"] = (df["finish_variance_days"] > 0) & ~done
    df["critical"] = (_col(df, "total_float") <= 0) & ~done
    return df


def prepare(df: pd.DataFrame, duration_unit="auto", pct_fraction="auto"):
    """Clean any raw export. Returns (dataframe, info)."""
    df = normalise(df).reset_index(drop=True)
    info = {"excluded_loe_wbs": 0}
    if "activity_id" not in df:
        raise ValueError("No Activity ID column found. Detected columns: " + ", ".join(map(str, df.columns[:25])))

    for c in DATE_COLS:
        if c in df:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in NUM_COLS:
        if c in df:
            df[c] = to_num(df[c])

    # LOE and WBS-summary activities must not drive progress
    if "task_type" in df:
        mask = df["task_type"].astype(str).str.contains("LOE|Level of Effort|WBS", case=False, regex=True)
        info["excluded_loe_wbs"] = int(mask.sum())
        df = df[~mask].reset_index(drop=True)

    # durations / float -> days
    factor = 1.0
    if duration_unit == "hours":
        factor = 8.0
    elif duration_unit == "auto":
        for c in DUR_COLS:
            if c in df and df[c].abs().median() > 200:
                factor = 8.0
                break
    if factor != 1.0:
        for c in DUR_COLS:
            if c in df:
                df[c] = df[c] / factor

    # ---- actual % complete
    avail = {}
    for key, _, _ in PCT_SOURCES:
        if key in df and df[key].notna().any():
            v = _scale_pct(df[key], pct_fraction)
            if v.fillna(0).abs().sum() > 0:
                avail[key] = v
    labels = {k: lab for k, lab, _ in PCT_SOURCES}
    codes = {k: c for k, _, c in PCT_SOURCES}
    pct, metric = pd.Series(np.nan, index=df.index), "Unavailable"
    if avail:
        k0 = next(iter(avail))
        pct, metric = avail[k0].copy(), labels[k0]
        if "complete_pct_type" in df and len(avail) > 1:
            t = df["complete_pct_type"].astype(str)
            for key, v in avail.items():
                pct = pct.where(~t.eq(codes[key]), v)
            metric = "Per-activity P6 % complete type"

    status = df["status"].astype(str) if "status" in df else pd.Series("", index=df.index)
    af, ast = _col(df, "actual_finish", pd.NaT), _col(df, "actual_start", pd.NaT)
    if pct.isna().all():
        if "status" in df:
            pct = pd.Series(np.where(status.str.contains("complete", case=False), 100.0, 0.0), index=df.index)
            metric = "Derived from Status (no % field in file)"
        elif af.notna().any() or ast.notna().any():
            pct = pd.Series(np.where(af.notna(), 100.0, 0.0), index=df.index)
            metric = "Derived from actual dates (no % field in file)"
    done = status.str.contains("complete", case=False) | (pct >= 100) | af.notna()
    active = status.str.contains("progress|active", case=False) | ((pct > 0) & (pct < 100)) | ast.notna()
    df["status_bucket"] = np.select([done, active], ["Completed", "In Progress"], default="Not Started")
    df["actual_pct"] = pct.where(~done, 100.0).clip(0, 100)
    df["pct_metric"] = metric

    # ---- weights
    df["weight"], df["weight_basis"] = np.nan, "Equal (no units/duration)"
    if "budgeted_units" in df and (df["budgeted_units"] > 0).any():
        df["weight"], df["weight_basis"] = df["budgeted_units"], "Budgeted Units"
    elif "original_duration" in df and (df["original_duration"] > 0).any():
        df["weight"], df["weight_basis"] = df["original_duration"], "Original Duration"
    df["weight"] = df["weight"].fillna(0).clip(lower=0)
    if df["weight"].sum() == 0:
        df["weight"] = 1.0

    # ---- forecast finish: actual if done, else forecast, else baseline
    fin = _col(df, "finish", pd.NaT)
    fin = af.where(af.notna(), fin)
    df["forecast_finish"] = fin.where(fin.notna(), _col(df, "baseline_finish", pd.NaT))
    df = add_flags(df)
    return df, info


# ---------------------------------------------------------------- XER
def _xer_tables(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    tables, cur, fields = {}, None, None
    for line in text.splitlines():
        p = line.split("\t")
        if p[0] == "%T" and len(p) > 1:
            cur, fields = p[1].strip(), None
            tables[cur] = []
        elif p[0] == "%F" and cur:
            fields = [x.strip() for x in p[1:]]
        elif p[0] == "%R" and cur and fields:
            tables[cur].append(dict(zip(fields, p[1:])))
    return {k: pd.DataFrame(v) for k, v in tables.items()}


def list_xer_projects(raw: bytes) -> pd.DataFrame:
    T = _xer_tables(raw)
    task, proj = T.get("TASK"), T.get("PROJECT")
    if task is None or "proj_id" not in task:
        return pd.DataFrame(columns=["proj_id", "name", "tasks"])
    counts = task["proj_id"].value_counts()
    names = {}
    if proj is not None and "proj_id" in proj:
        col = "proj_short_name" if "proj_short_name" in proj else proj.columns[0]
        names = dict(zip(proj["proj_id"], proj[col]))
    return pd.DataFrame({"proj_id": counts.index, "name": [names.get(i, i) for i in counts.index],
                         "tasks": counts.values})


def parse_xer(raw: bytes, proj_id=None):
    T = _xer_tables(raw)
    task = T.get("TASK")
    if task is None or task.empty:
        raise ValueError("No TASK table found in this XER file.")
    meta = {"source": "XER"}
    if "proj_id" in task:
        if proj_id is None:
            proj_id = task["proj_id"].value_counts().idxmax()
        task = task[task["proj_id"] == str(proj_id)].copy()
    proj = T.get("PROJECT")
    if proj is not None and "proj_id" in proj:
        pr = proj[proj["proj_id"] == str(proj_id)]
        if len(pr):
            pr = pr.iloc[0]
            meta["project_name"] = pr.get("proj_short_name") or None
            meta["data_date"] = pd.to_datetime(pr.get("last_recalc_date"), errors="coerce")
    task = task.reset_index(drop=True)
    idx = task.index

    def g(c):
        return task[c] if c in task else pd.Series(np.nan, index=idx)

    def dt(c):
        return pd.to_datetime(g(c), errors="coerce")

    # calendars: hours per day (default 8)
    hpd = pd.Series(8.0, index=idx)
    cal = T.get("CALENDAR")
    if cal is not None and {"clndr_id", "day_hr_cnt"} <= set(cal.columns) and "clndr_id" in task:
        m = dict(zip(cal["clndr_id"], to_num(cal["day_hr_cnt"])))
        hpd = task["clndr_id"].map(m).fillna(8.0).replace(0, 8.0)
    orig, rem = to_num(g("target_drtn_hr_cnt")) / hpd, to_num(g("remain_drtn_hr_cnt")) / hpd
    tf = to_num(g("total_float_hr_cnt")) / hpd

    # resources / units / cost
    agg = pd.DataFrame()
    rs = T.get("TASKRSRC")
    if rs is not None and len(rs) and "task_id" in rs:
        rs = rs.copy()
        for c in ["target_qty", "act_reg_qty", "act_ot_qty", "remain_qty", "target_cost", "act_reg_cost", "act_ot_cost"]:
            rs[c] = to_num(rs[c]) if c in rs else 0.0
        rs["act_qty"] = rs["act_reg_qty"].fillna(0) + rs["act_ot_qty"].fillna(0)
        rs["act_cost"] = rs["act_reg_cost"].fillna(0) + rs["act_ot_cost"].fillna(0)
        agg = rs.groupby("task_id").agg(budgeted_units=("target_qty", "sum"), actual_units=("act_qty", "sum"),
                                        remaining_units=("remain_qty", "sum"), budgeted_cost=("target_cost", "sum"),
                                        actual_cost=("act_cost", "sum"))
        names = T.get("RSRC")
        if names is not None and {"rsrc_id", "rsrc_name"} <= set(names.columns) and "rsrc_id" in rs:
            prim = (rs.sort_values("target_qty", ascending=False).drop_duplicates("task_id")[["task_id", "rsrc_id"]]
                    .merge(names[["rsrc_id", "rsrc_name"]], on="rsrc_id", how="left").set_index("task_id")["rsrc_name"])
            agg["resource"] = prim
    a = agg.reindex(task["task_id"].values) if len(agg) else pd.DataFrame(index=range(len(task)))
    a.index = idx

    def A(c):
        return a[c] if c in a else pd.Series(np.nan, index=idx)

    # % complete types
    status = g("status_code").astype(str)
    dpct = ((orig - rem) / orig * 100).where(orig > 0).clip(0, 100)
    dpct = dpct.where(~status.eq("TK_Complete"), 100).where(~status.eq("TK_NotStart"), 0)
    act, remu = A("actual_units"), A("remaining_units")
    upct = (100 * act / (act + remu)).where((act + remu) > 0)

    # dates: actual -> remaining -> early
    act_s, act_f = dt("act_start_date"), dt("act_end_date")
    start = act_s.where(act_s.notna(), dt("restart_date").where(dt("restart_date").notna(), dt("early_start_date")))
    finish = act_f.where(act_f.notna(), dt("reend_date").where(dt("reend_date").notna(), dt("early_end_date")))

    # WBS: wbs = parent level, sub_wbs = own level
    wbs_s = pd.Series(np.nan, index=idx, dtype=object)
    sub_s = pd.Series(np.nan, index=idx, dtype=object)
    pw = T.get("PROJWBS")
    if pw is not None and "wbs_id" in pw and "wbs_id" in task:
        ncol = "wbs_name" if "wbs_name" in pw else ("wbs_short_name" if "wbs_short_name" in pw else None)
        if ncol:
            name = dict(zip(pw["wbs_id"], pw[ncol]))
            parent = dict(zip(pw["wbs_id"], pw["parent_wbs_id"])) if "parent_wbs_id" in pw else {}
            root = set(pw.loc[pw["proj_node_flag"].eq("Y"), "wbs_id"]) if "proj_node_flag" in pw else set()
            own = task["wbs_id"].map(name)
            par = task["wbs_id"].map(parent)
            par_name = par.map(name)
            is_sub = par.notna() & ~par.isin(root) & par_name.notna()
            wbs_s, sub_s = own.where(~is_sub, par_name), own.where(is_sub)

    # activity codes / discipline
    disc, code = pd.Series(np.nan, index=idx, dtype=object), pd.Series(np.nan, index=idx, dtype=object)
    ta, ac, at = T.get("TASKACTV"), T.get("ACTVCODE"), T.get("ACTVTYPE")
    if ta is not None and ac is not None and {"task_id", "actv_code_id"} <= set(ta.columns) and "actv_code_id" in ac:
        short = ac["short_name"] if "short_name" in ac else ac["actv_code_id"]
        full = ac["actv_code_name"] if "actv_code_name" in ac else short
        ac = ac.assign(label=full.where(full.astype(str).str.strip() != "", short))
        j = ta.merge(ac[["actv_code_id", "label"]], on="actv_code_id", how="left")
        if at is not None and "actv_code_type_id" in j and {"actv_code_type_id", "actv_code_type"} <= set(at.columns):
            j = j.merge(at[["actv_code_type_id", "actv_code_type"]], on="actv_code_type_id", how="left")
            is_d = j["actv_code_type"].astype(str).str.contains("discipline", case=False)
        else:
            is_d = pd.Series(False, index=j.index)
        d = j[is_d].drop_duplicates("task_id").set_index("task_id")["label"]
        c = j[~is_d].drop_duplicates("task_id").set_index("task_id")["label"]
        disc, code = task["task_id"].map(d), task["task_id"].map(c)

    out = pd.DataFrame({
        "activity_id": g("task_code"), "activity_name": g("task_name"), "status": g("status_code"),
        "task_type": g("task_type"), "complete_pct_type": g("complete_pct_type"),
        "physical_pct": to_num(g("phys_complete_pct")), "duration_pct": dpct, "units_pct": upct,
        "original_duration": orig, "remaining_duration": rem, "total_float": tf,
        "baseline_start": g("target_start_date"), "baseline_finish": g("target_end_date"),
        "actual_start": g("act_start_date"), "actual_finish": g("act_end_date"),
        "start": start, "finish": finish,
        "wbs": wbs_s, "sub_wbs": sub_s, "activity_code": code, "discipline": disc, "resource": A("resource"),
        "budgeted_units": A("budgeted_units"), "actual_units": A("actual_units"),
        "remaining_units": A("remaining_units"), "budgeted_cost": A("budgeted_cost"),
        "actual_cost": A("actual_cost"),
    })
    return out, meta


# ---------------------------------------------------------------- XML
def parse_xml(raw: bytes):
    root = ET.fromstring(raw)
    for el in root.iter():  # drop namespaces
        el.tag = re.sub(r"\{.*\}", "", el.tag)
    acts = root.findall(".//Activity")
    rows = [{ch.tag: ch.text for ch in a if len(ch) == 0} for a in acts]
    if not rows:
        raise ValueError("No Activity elements found in this XML file.")
    meta = {"source": "XML"}
    p = root.find(".//Project")
    if p is not None:
        meta["project_name"] = p.findtext("Name") or p.findtext("Id")
        dd = p.findtext("DataDate") or p.findtext("LastSummarizedDate")
        meta["data_date"] = pd.to_datetime(dd, errors="coerce")
    return pd.DataFrame(rows), meta


# ---------------------------------------------------------------- entry point
def load_file(name: str, raw: bytes, proj_id=None, duration_unit="auto", pct_fraction="auto"):
    n, meta, unit = name.lower(), {}, duration_unit
    if n.endswith(".xer"):
        df, meta = parse_xer(raw, proj_id)
        unit = "days"  # already converted using each activity's calendar
    elif n.endswith(".xml"):
        df, meta = parse_xml(raw)
        unit = "hours"
    elif n.endswith(".csv"):
        try:
            df = pd.read_csv(io.BytesIO(raw))
        except UnicodeDecodeError:
            df = pd.read_csv(io.BytesIO(raw), encoding="latin-1")
    else:
        df = pd.read_excel(io.BytesIO(raw))
    df, info = prepare(df, unit, pct_fraction)
    meta.update(info)
    if not meta.get("data_date") or pd.isna(meta.get("data_date")):
        cands = [df[c].max() for c in ("actual_finish", "actual_start") if c in df and df[c].notna().any()]
        meta["data_date"] = max(cands) if cands else pd.Timestamp.today().normalize()
    return df, meta
