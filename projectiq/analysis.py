"""Tables behind the Progress Monitoring tabs. Everything is calculated from the uploaded schedule; nothing is invented."""
import json
from io import BytesIO

import numpy as np
import pandas as pd

from . import charts
from .analytics import enrich_activities, project_metrics

STATUS_ORDER = ["Completed", "In Progress", "Not Started"]


class Cfg:
    def __init__(self, tol=1.0, behind=5.0, crit_float=0.0, near_float=10.0):
        self.tol, self.behind, self.crit_float, self.near_float = tol, max(behind, tol), crit_float, max(near_float, crit_float)


def _num(s):
    return pd.to_numeric(s, errors="coerce")


def prepare(acts, data_date, cfg=None):
    """Enriched activities plus status, variance, slips, delay flags and reasons."""
    cfg = cfg or Cfg()
    e = enrich_activities(acts, data_date=data_date)
    if e.empty:
        return e
    dd = pd.to_datetime(data_date, errors="coerce")
    e["actual_pct"] = _num(e["actual_pct"])
    e["planned_pct"] = _num(e["planned_pct"])
    pct = e["actual_pct"].fillna(0)
    e["status_calc"] = np.where(pct >= 100, "Completed", np.where(pct > 0, "In Progress", "Not Started"))
    e["variance_pp"] = e["actual_pct"] - e["planned_pct"]
    tf = _num(e["total_float_days"]) if "total_float_days" in e else pd.Series(np.nan, index=e.index)
    e["total_float_days"] = tf
    open_ = pct < 100
    e["critical"] = open_ & tf.notna() & (tf <= cfg.crit_float)
    e["near_critical"] = open_ & tf.notna() & (tf > cfg.crit_float) & (tf <= cfg.near_float)
    e["behind"] = open_ & e["variance_pp"].notna() & (e["variance_pp"] < -cfg.tol)
    e["late_start"] = (pct <= 0) & e["start_dt"].notna() & (e["start_dt"] < dd)
    e["past_finish"] = open_ & e["finish_dt"].notna() & (e["finish_dt"] < dd)
    e["late_finish"] = open_ & e["finish_dt"].notna() & e["baseline_finish_dt"].notna() & (e["finish_dt"] > e["baseline_finish_dt"])
    e["start_slip_d"] = (e["start_dt"] - e["baseline_start_dt"]).dt.days
    e["finish_slip_d"] = (e["finish_dt"] - e["baseline_finish_dt"]).dt.days
    e["delayed"] = e["behind"] | e["late_start"] | e["past_finish"] | e["late_finish"]
    e["criticality"] = np.where(e["critical"], "Critical", np.where(e["near_critical"], "Near-critical", ""))

    def reason(r):
        out = []
        if r["behind"]:
            out.append(f"Behind plan by {abs(r['variance_pp']):.0f} pp")
        if r["past_finish"]:
            out.append(f"Finish date passed {(dd - r['finish_dt']).days} d ago")
        if r["late_start"]:
            out.append(f"Start date passed {(dd - r['start_dt']).days} d ago, not started")
        if r["late_finish"]:
            out.append(f"Finish {int(r['finish_slip_d'])} d after baseline")
        return "; ".join(out)
    e["delay_reason"] = [reason(r) if r["delayed"] else "" for _, r in e.iterrows()]

    wl1 = e["wbs_l1"] if "wbs_l1" in e else pd.Series(None, index=e.index)
    wbs = e["wbs"] if "wbs" in e else pd.Series(None, index=e.index)
    e["wbs_top"] = wl1.fillna(wbs).fillna("(no WBS)")
    wl2 = e["wbs_l2"] if "wbs_l2" in e else pd.Series(None, index=e.index)
    e["wbs_sub"] = np.where(wl2.notna() & wl1.notna(), wl1.astype(str) + " > " + wl2.astype(str), e["wbs_top"])
    return e


# ------------------------------------------------------------------ roll-ups
def _wmean(s, w):
    s, w = _num(s), _num(w)
    ok = s.notna() & w.notna() & (w > 0)
    return float((s[ok] * w[ok]).sum() / w[ok].sum()) if ok.any() else np.nan


def rag(actual, variance, cfg):
    if pd.isna(actual) or pd.isna(variance):
        return "n/a"
    if actual >= 99.9:
        return "Complete"
    if variance < -cfg.behind:
        return "Behind"
    if variance < -cfg.tol:
        return "Watch"
    return "Ahead" if variance > cfg.tol else "On Track"


def rollup(e, col, label, cfg):
    rows = []
    if e.empty or col not in e:
        return pd.DataFrame()
    for key, g in e.groupby(col, dropna=True, sort=False):
        pl, ac = _wmean(g["planned_pct"], g["weight"]), _wmean(g["actual_pct"], g["weight"])
        var = ac - pl if not (pd.isna(pl) or pd.isna(ac)) else np.nan
        rows.append({label: key, "Activities": len(g), "Planned %": pl, "Actual %": ac, "Variance (pp)": var,
                     "SPI": ac / pl if pl and pl > 0 and not pd.isna(ac) else np.nan,
                     "Delayed": int(g["delayed"].sum()), "Critical": int(g["critical"].sum()), "Status": rag(ac, var, cfg)})
    return pd.DataFrame(rows)


def code_rollups(e, cfg):
    parts = []
    for col in [c for c in e.columns if c.startswith("code__")]:
        r = rollup(e[e[col].notna()], col, "Code Value", cfg)
        if not r.empty:
            r.insert(0, "Code Type", col[6:])
            parts.append(r)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def resource_table(e):
    rows = []
    if "res_json" not in e:
        return pd.DataFrame()
    for _, r in e[e["res_json"].notna()].iterrows():
        try:
            items = json.loads(r["res_json"])
        except Exception:
            continue
        for it in items:
            rows.append({"Resource": it.get("r"), "Type": it.get("t"), "b": float(it.get("b") or 0), "a": float(it.get("a") or 0),
                         "aid": r["activity_id"], "pl": r["planned_pct"], "ac": r["actual_pct"]})
    if not rows:
        return pd.DataFrame()
    a = pd.DataFrame(rows)
    out = []
    for (res, typ), g in a.groupby(["Resource", "Type"], sort=False):
        b = g["b"].sum()
        out.append({"Resource": res, "Type": typ, "Activities": g["aid"].nunique(), "Budget Units": b, "Actual Units": g["a"].sum(),
                    "Units Consumed %": g["a"].sum() / b * 100 if b > 0 else np.nan,
                    "Planned %": _wmean(g["pl"], g["b"]), "Actual %": _wmean(g["ac"], g["b"])})
    r = pd.DataFrame(out)
    r["Variance (pp)"] = r["Actual %"] - r["Planned %"]
    return r.sort_values("Budget Units", ascending=False, ignore_index=True)


def activity_table(df):
    if df is None or df.empty:
        return pd.DataFrame()
    t = pd.DataFrame({
        "Activity ID": df["activity_id"], "Activity Name": df["activity_name"], "WBS": df["wbs_top"], "Status": df["status_calc"],
        "Planned %": df["planned_pct"], "Actual %": df["actual_pct"], "Variance (pp)": df["variance_pp"],
        "Baseline Start": df["baseline_start_dt"], "Baseline Finish": df["baseline_finish_dt"],
        "Forecast Start": df["start_dt"], "Forecast Finish": df["finish_dt"],
        "Start Slip (d)": df["start_slip_d"], "Finish Slip (d)": df["finish_slip_d"], "Float (d)": df["total_float_days"],
        "Criticality": df["criticality"], "Delay Reason": df["delay_reason"]})
    return t.reset_index(drop=True)


def status_summary(e):
    n, w = len(e), _num(e["weight"]).sum()
    rows = []
    for s in STATUS_ORDER:
        g = e[e["status_calc"] == s]
        rows.append({"Status": s, "Activities": len(g), "% of Activities": len(g) / n * 100 if n else np.nan,
                     "% of Weight": _num(g["weight"]).sum() / w * 100 if w else np.nan})
    return pd.DataFrame(rows)


def overall_table(e, data_date, cfg):
    m = project_metrics(e, data_date)
    ac, pl, var = m["actual_progress"], m["planned_progress"], m["progress_variance"]
    bf = e["baseline_finish_dt"].dropna().max()
    ff = pd.to_datetime(m["forecast_finish"], errors="coerce") if m.get("forecast_finish") else pd.NaT
    f = lambda v, nd=1, s="": "n/a" if v is None or pd.isna(v) else f"{v:,.{nd}f}{s}"
    rows = [("Data date", str(data_date)), ("Weighted actual progress", f(ac, 1, "%")), ("Weighted planned progress", f(pl, 1, "%")),
            ("Variance", f(var, 1, " pp")), ("Schedule performance index (SPI)", f(ac / pl if pl else None, 2)), ("Status", rag(ac if ac is not None else np.nan, var if var is not None else np.nan, cfg)),
            ("Activities", f"{len(e):,}"), ("Completed", f"{int((e['status_calc'] == 'Completed').sum()):,}"),
            ("In progress", f"{int((e['status_calc'] == 'In Progress').sum()):,}"), ("Not started", f"{int((e['status_calc'] == 'Not Started').sum()):,}"),
            ("Delayed", f"{int(e['delayed'].sum()):,}"), ("Critical (open)", f"{int(e['critical'].sum()):,}"), ("Near-critical (open)", f"{int(e['near_critical'].sum()):,}"),
            ("Baseline finish", bf.strftime("%d-%b-%Y") if pd.notna(bf) else "n/a"), ("Forecast finish", ff.strftime("%d-%b-%Y") if pd.notna(ff) else "n/a"),
            ("Finish slip", f"{(ff - bf).days:+d} days" if pd.notna(bf) and pd.notna(ff) else "n/a")]
    return pd.DataFrame(rows, columns=["Measure", "Value"])


def basis_table(e):
    g = e.groupby("progress_basis").agg(Activities=("activity_id", "size"), Weight=("weight", "sum")).reset_index().rename(columns={"progress_basis": "Basis"})
    return g


def monthly_table(e, data_date):
    dd = pd.to_datetime(data_date, errors="coerce")
    cols = [c for c in ["baseline_start_dt", "baseline_finish_dt", "start_dt", "finish_dt", "actual_start_dt"] if c in e]
    allv = pd.concat([e[c] for c in cols]).dropna()
    if allv.empty or pd.isna(dd):
        return pd.DataFrame()
    months = pd.period_range(allv.min(), max(allv.max(), dd), freq="M")[:120]
    ends = np.array([(m.end_time.normalize() - charts.EPOCH).days for m in months], float)
    d_d = (dd - charts.EPOCH).days
    base, _, fc = charts.curves_at(e, data_date, ends)
    _, act, _ = charts.curves_at(e, data_date, np.minimum(ends, d_d))
    starts = np.array([(m.start_time.normalize() - charts.EPOCH).days for m in months])
    act = np.where(starts <= d_d, act, np.nan)
    fc = np.where(ends >= d_d, fc, np.nan)
    t = pd.DataFrame({"Month": [m.strftime("%b %Y") for m in months], "Planned cumulative %": base, "Actual cumulative %": act, "Forecast cumulative %": fc})
    t["Planned (month) %"] = t["Planned cumulative %"].diff().fillna(t["Planned cumulative %"])
    t["Actual (month) %"] = t["Actual cumulative %"].diff().fillna(t["Actual cumulative %"])
    return t[["Month", "Planned (month) %", "Actual (month) %", "Planned cumulative %", "Actual cumulative %", "Forecast cumulative %"]]


# ------------------------------------------------------------------ validation
def validation_table(e, data_date, meta=None):
    dd = pd.to_datetime(data_date, errors="coerce")
    meta = meta or {}
    pct = e["actual_pct"].fillna(0)
    ids = e["activity_id"].astype(str)
    rows = []

    def add(sev, check, mask, note):
        n = int(mask.sum()) if hasattr(mask, "sum") else int(mask)
        if n:
            ex = ", ".join(ids[mask].head(5)) if hasattr(mask, "sum") else ""
            rows.append({"Severity": sev, "Check": check, "Count": n, "Examples": ex, "Note": note})

    if pd.isna(dd):
        rows.append({"Severity": "High", "Check": "Data date missing", "Count": 1, "Examples": "", "Note": "Choose the data date when importing."})
    add("High", "Progress not available", e["actual_pct"].isna(), "No physical or duration % complete; these activities do not count in progress.")
    add("High", "Duplicate activity IDs", ids.duplicated(keep=False), "Activity IDs should be unique.")
    add("High", "Start after finish", e["start_dt"].notna() & e["finish_dt"].notna() & (e["start_dt"] > e["finish_dt"]), "Dates are in the wrong order.")
    add("High", "Actual dates after the data date", (e["actual_start_dt"] > dd) | (e["actual_finish_dt"] > dd), "Actual dates should not be in the future.")
    add("Medium", "Progress without an actual start", (pct > 0) & e["actual_start_dt"].isna(), "Cannot place this progress in time (S-curve, monthly).")
    add("Medium", "100% complete without an actual finish", (pct >= 100) & e["actual_finish_dt"].isna(), "Completed activities should have an actual finish.")
    add("Medium", "Actual finish but not 100%", e["actual_finish_dt"].notna() & (pct < 100), "Progress and dates disagree.")
    add("Medium", "No baseline dates", e["baseline_start_dt"].isna() | e["baseline_finish_dt"].isna(), "Planned progress cannot be calculated for these activities.")
    add("Medium", "Open activities without total float", (pct < 100) & e["total_float_days"].isna(), "Criticality is unknown.")
    add("Medium", "Zero or missing duration (no weight)", _num(e["original_duration"]).fillna(0) <= 0, "These activities do not influence weighted progress.")
    add("Low", "Not started but has an actual start", (pct <= 0) & e["actual_start_dt"].notna(), "Check the % complete.")
    if e["baseline_finish_dt"].notna().any() and (e["baseline_finish_dt"] == e["finish_dt"]).all():
        rows.append({"Severity": "Info", "Check": "Planned dates equal current dates", "Count": len(e), "Examples": "",
                     "Note": "The file has no separate baseline (XER target dates are used). Slips against baseline will show as zero."})
    if "wbs_l1" in e and e["wbs_l1"].isna().all():
        rows.append({"Severity": "Info", "Check": "No WBS levels in the file", "Count": 1, "Examples": "", "Note": "WBS views group by the activity's own WBS name."})
    if not any(c.startswith("code__") for c in e.columns):
        rows.append({"Severity": "Info", "Check": "No activity codes in the file", "Count": 1, "Examples": "", "Note": "The code and discipline views are empty."})
    if "res_json" not in e or e["res_json"].isna().all():
        rows.append({"Severity": "Info", "Check": "No resource assignments in the file", "Count": 1, "Examples": "", "Note": "The Resources view is empty."})
    order = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
    t = pd.DataFrame(rows, columns=["Severity", "Check", "Count", "Examples", "Note"])
    return t.sort_values("Severity", key=lambda s: s.map(order), ignore_index=True)


METHODOLOGY = [
    ("Weighted progress", "Each activity counts in proportion to its original duration. Weighted actual % = sum(actual % x duration) / sum(duration). Activities without a duration do not count."),
    ("Actual %", "Physical % complete when the file has it, otherwise duration % complete. The basis used is shown in Progress Analysis."),
    ("Planned %", "Linear between each activity's baseline start and finish, up to the data date. Weighted the same way. It does not use resource curves or working calendars."),
    ("Variance and SPI", "Variance = actual % - planned % (in percentage points). SPI = actual % / planned %."),
    ("Status labels", "Complete when actual is at least 99.9%. Behind when variance is below the Behind threshold, Watch when below the tolerance, Ahead when above the tolerance, otherwise On Track."),
    ("Critical and near-critical", "Critical = open activity with total float at or below the critical limit (default 0 days). Near-critical = float above that and up to the near-critical limit (default 10 days). Float is read from the file, not recalculated."),
    ("Delayed", "An open activity is delayed when it is behind plan, its finish date has passed, it has not started although its start date has passed, or its finish is later than its baseline finish."),
    ("S-curve and monthly", "Baseline curve uses baseline dates. The actual curve before the data date is reconstructed from actual start and finish dates, because one schedule file stores only today's progress. Forecast runs from the data date to each activity's forecast finish."),
    ("Forecast finish", "The latest forecast finish among activities that are not complete. It is read from the file, not recalculated."),
]
LIMITS = [
    "XER target dates are used as the baseline unless the file is an MS Project file with a baseline. Slips against baseline then show as zero.",
    "A single file has no progress history, so the actual S-curve and monthly actuals are reconstructed. Upload updates over time for real snapshots.",
    "Missing data (dates, resources, codes, float) is reported in Data Validation and never filled with invented values.",
    "AI text only restates calculated numbers and should be checked before it is shared.",
]


# ------------------------------------------------------------------ Excel
def build_workbook(tables, header):
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    out = BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl", datetime_format="dd-mmm-yyyy") as xw:
        pd.DataFrame(list(header.items()), columns=["Item", "Value"]).to_excel(xw, sheet_name="Summary", index=False)
        for name, df in tables.items():
            if df is not None and not df.empty:
                df.to_excel(xw, sheet_name=str(name)[:31], index=False)
        pd.DataFrame([(k, v) for k, v in METHODOLOGY] + [("Limitation", x) for x in LIMITS], columns=["Topic", "Description"]).to_excel(xw, sheet_name="Methodology", index=False)
        for ws in xw.book.worksheets:
            for c in ws[1]:
                c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="4F46E5")
                c.alignment = Alignment(vertical="center", wrap_text=True)
            ws.freeze_panes = "A2"
            for i, col in enumerate(ws.columns, 1):
                width = max((len(str(c.value)) if c.value is not None else 0) for c in list(col)[:300])
                ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 60)
    return out.getvalue()
