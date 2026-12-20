"""Compare two schedule updates of the same project."""
import pandas as pd
from projectiq.analytics import enrich_activities, project_metrics


def _summary(df, data_date):
    e = enrich_activities(df, data_date=data_date)
    m = project_metrics(e, data_date)
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0) if "actual_pct" in e else pd.Series(0, index=e.index)
    late = int(e["is_late"].fillna(False).astype(bool).sum()) if "is_late" in e else 0
    crit = int(e["is_critical"].fillna(False).astype(bool).sum()) if "is_critical" in e else 0
    return e, {
        "actual": m.get("actual_progress"),
        "planned": m.get("planned_progress"),
        "variance": m.get("progress_variance"),
        "forecast": m.get("forecast_finish"),
        "activities": int(len(e)),
        "completed": int((pct >= 100).sum()),
        "late": late,
        "critical": crit,
    }


def _num(v, nd=1, suffix=""):
    return "N/A" if v is None or pd.isna(v) else f"{float(v):.{nd}f}{suffix}"


def _diff(a, b, nd=1, suffix=""):
    if a is None or b is None or pd.isna(a) or pd.isna(b):
        return "N/A"
    return f"{float(b) - float(a):+.{nd}f}{suffix}"


def compare_uploads(df_old, date_old, df_new, date_new):
    """Returns (measures_table, movers_table, notes)."""
    e_old, s_old = _summary(df_old, date_old)
    e_new, s_new = _summary(df_new, date_new)

    rows = [
        {"Measure": "Weighted actual progress (%)", "Older": _num(s_old["actual"]), "Newer": _num(s_new["actual"]), "Change": _diff(s_old["actual"], s_new["actual"], 1, " pp")},
        {"Measure": "Planned progress (%)", "Older": _num(s_old["planned"]), "Newer": _num(s_new["planned"]), "Change": _diff(s_old["planned"], s_new["planned"], 1, " pp")},
        {"Measure": "Progress variance (pp)", "Older": _num(s_old["variance"]), "Newer": _num(s_new["variance"]), "Change": _diff(s_old["variance"], s_new["variance"], 1, " pp")},
    ]
    fo = pd.to_datetime(s_old["forecast"], errors="coerce") if s_old["forecast"] else pd.NaT
    fn = pd.to_datetime(s_new["forecast"], errors="coerce") if s_new["forecast"] else pd.NaT
    shift = f"{(fn - fo).days:+d} days" if pd.notna(fo) and pd.notna(fn) else "N/A"
    rows.append({"Measure": "Forecast finish", "Older": s_old["forecast"] or "N/A", "Newer": s_new["forecast"] or "N/A", "Change": shift})
    for label, k in [("Total activities", "activities"), ("Completed activities", "completed"),
                     ("Late activities", "late"), ("Critical / near-critical", "critical")]:
        rows.append({"Measure": label, "Older": str(s_old[k]), "Newer": str(s_new[k]), "Change": f"{s_new[k] - s_old[k]:+d}"})
    measures = pd.DataFrame(rows)

    # activity level changes
    def slim(e):
        keep = [c for c in ["activity_id", "activity_name", "actual_pct", "finish_dt"] if c in e.columns]
        x = e[keep].copy()
        return x.drop_duplicates("activity_id") if "activity_id" in x else x

    movers = pd.DataFrame()
    notes = []
    if "activity_id" in e_old.columns and "activity_id" in e_new.columns:
        o, n = slim(e_old), slim(e_new)
        mg = n.merge(o, on="activity_id", how="inner", suffixes=("_new", "_old"))
        mg["Progress change (pp)"] = pd.to_numeric(mg.get("actual_pct_new"), errors="coerce").fillna(0) - pd.to_numeric(mg.get("actual_pct_old"), errors="coerce").fillna(0)
        if "finish_dt_new" in mg and "finish_dt_old" in mg:
            mg["Finish moved (days)"] = (mg["finish_dt_new"] - mg["finish_dt_old"]).dt.days
        else:
            mg["Finish moved (days)"] = pd.NA
        changed = mg[(mg["Progress change (pp)"].abs() > 0.05) | (mg["Finish moved (days)"].fillna(0) != 0)].copy()
        changed["_k"] = changed["Finish moved (days)"].abs().fillna(0)
        changed = changed.sort_values(["_k", "Progress change (pp)"], ascending=[False, False]).head(50)
        movers = pd.DataFrame({
            "Activity ID": changed["activity_id"],
            "Activity": changed.get("activity_name_new"),
            "Progress before (%)": pd.to_numeric(changed.get("actual_pct_old"), errors="coerce").round(1),
            "Progress now (%)": pd.to_numeric(changed.get("actual_pct_new"), errors="coerce").round(1),
            "Progress change (pp)": changed["Progress change (pp)"].round(1),
            "Finish before": changed.get("finish_dt_old").dt.strftime("%Y-%m-%d") if "finish_dt_old" in changed else None,
            "Finish now": changed.get("finish_dt_new").dt.strftime("%Y-%m-%d") if "finish_dt_new" in changed else None,
            "Finish moved (days)": changed["Finish moved (days)"],
        }).reset_index(drop=True)
        added = len(set(n["activity_id"]) - set(o["activity_id"]))
        removed = len(set(o["activity_id"]) - set(n["activity_id"]))
        notes.append(f"{added} new activities in the newer update, {removed} activities removed.")
    return measures, movers, notes
