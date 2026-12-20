"""Per-snapshot summary numbers. Stored with every upload so the portfolio, compare and history views load fast."""
import pandas as pd

from .analytics import enrich_activities, project_metrics

DELAYED_PP = 5.0   # a project is "delayed" when actual is more than this many points below plan


def snapshot_summary(df, data_date):
    e = enrich_activities(df, data_date=data_date)
    m = project_metrics(e, data_date)
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0) if "actual_pct" in e else pd.Series(0, index=e.index)
    is_late = e["is_late"].fillna(False).astype(bool) if "is_late" in e else pd.Series(False, index=e.index)
    is_crit = e["is_critical"].fillna(False).astype(bool) if "is_critical" in e else pd.Series(False, index=e.index)
    bf = e["baseline_finish_dt"].dropna().max() if "baseline_finish_dt" in e else None
    ff = pd.to_datetime(m["forecast_finish"], errors="coerce") if m.get("forecast_finish") else None
    slip = (ff - bf).days if (bf is not None and ff is not None and pd.notna(bf) and pd.notna(ff)) else None
    return {
        "data_date": str(data_date), "activities": int(len(e)), "completed": int((pct >= 100).sum()),
        "in_progress": int(((pct > 0) & (pct < 100)).sum()), "not_started": int((pct <= 0).sum()),
        "late": int(is_late.sum()), "critical_open": int((is_crit & (pct < 100)).sum()),
        "actual": None if m["actual_progress"] is None else round(float(m["actual_progress"]), 2),
        "planned": None if m["planned_progress"] is None else round(float(m["planned_progress"]), 2),
        "variance": None if m["progress_variance"] is None else round(float(m["progress_variance"]), 2),
        "forecast_finish": m.get("forecast_finish"),
        "baseline_finish": bf.strftime("%Y-%m-%d") if bf is not None and pd.notna(bf) else None,
        "slip_days": slip,
    }


def derive_status(summary):
    """Status worked out from the latest snapshot. A person can override it on the project record."""
    if not summary or summary.get("actual") is None:
        return "Not Started"
    if summary["actual"] >= 99.9 or (summary.get("activities") and summary.get("completed") == summary["activities"]):
        return "Completed"
    if summary["actual"] <= 0 and not summary.get("in_progress") and not summary.get("completed"):
        return "Not Started"
    return "Ongoing"
