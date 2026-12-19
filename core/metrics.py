"""All the numbers: planned %, weighted progress, EVM, S-curve, comparisons."""
import numpy as np
import pandas as pd


def has(df, col):
    return col in df and df[col].notna().any()


def planned_pct(df, data_date):
    """Linear time-elapsed % between baseline start and finish. Zero-length tasks are 0/100."""
    if not (has(df, "baseline_start") and has(df, "baseline_finish")):
        return pd.Series(np.nan, index=df.index)
    dd = pd.Timestamp(data_date)
    bs, bf = df["baseline_start"], df["baseline_finish"]
    span = (bf - bs).dt.total_seconds()
    el = (dd - bs).dt.total_seconds()
    pct = (el / span.where(span > 0)).clip(0, 1) * 100
    zero = np.where(bf.notna(), (bf <= dd) * 100.0, np.nan)
    return pct.where(span > 0, zero)


def weighted_pair(df):
    """(planned, actual) weighted on the SAME rows, so the variance is fair."""
    if "planned_pct" not in df:
        return np.nan, np.nan
    d = df.dropna(subset=["planned_pct", "actual_pct"])
    w = d["weight"].sum()
    if not len(d) or w <= 0:
        return np.nan, np.nan
    return float((d["weight"] * d["planned_pct"]).sum() / w), float((d["weight"] * d["actual_pct"]).sum() / w)


def group_progress(df, by):
    if not has(df, by) or "planned_pct" not in df:
        return pd.DataFrame()
    key = df[by].fillna("(blank)").astype(str)
    counts = df.groupby(key).size().rename("Activities")
    d = df.dropna(subset=["planned_pct", "actual_pct"]).copy()
    d["_k"] = key
    d["_wp"], d["_wa"] = d["weight"] * d["planned_pct"], d["weight"] * d["actual_pct"]
    g = d.groupby("_k").agg(W=("weight", "sum"), WP=("_wp", "sum"), WA=("_wa", "sum"))
    g = g[g["W"] > 0]
    out = pd.DataFrame({"Planned %": g["WP"] / g["W"], "Actual %": g["WA"] / g["W"]})
    out["Variance %"] = out["Actual %"] - out["Planned %"]
    out = counts.to_frame().join(out, how="inner").reset_index().rename(columns={"index": "Group", "_k": "Group"})
    out.columns = ["Group"] + list(out.columns[1:])
    return out.sort_values("Variance %").reset_index(drop=True)


def evm(f):
    """Earned value per activity. Uses cost if the file has it, else units."""
    d = f.dropna(subset=["planned_pct", "actual_pct"]) if "planned_pct" in f else f.iloc[0:0]
    for basis, bcol, acol in [("cost", "budgeted_cost", "actual_cost"), ("units", "budgeted_units", "actual_units")]:
        if has(f, bcol) and f[bcol].fillna(0).sum() > 0:
            bac = float(f[bcol].fillna(0).sum())
            b = d[bcol].fillna(0)
            pv, ev = float((b * d["planned_pct"] / 100).sum()), float((b * d["actual_pct"] / 100).sum())
            ac = float(f[acol].fillna(0).sum()) if has(f, acol) else np.nan
            spi = ev / pv if pv > 0 else np.nan
            cpi = ev / ac if ac and ac > 0 else np.nan
            return {"basis": basis, "bac": bac, "pv": pv, "ev": ev, "ac": ac, "spi": spi, "cpi": cpi,
                    "tcpi": (bac - ev) / (bac - ac) if ac == ac and bac > ac else np.nan,
                    "eac": bac / cpi if cpi == cpi and cpi > 0 else np.nan}
    return None


def headline(f):
    pl, ac = weighted_pair(f)
    h = {"total": len(f), "planned": pl, "actual": ac,
         "variance": ac - pl if pl == pl and ac == ac else np.nan,
         "completed": int((f.status_bucket == "Completed").sum()),
         "in_progress": int((f.status_bucket == "In Progress").sum()),
         "not_started": int((f.status_bucket == "Not Started").sum()),
         "delayed": int(f.delayed.sum()), "critical": int(f.critical.sum()),
         "baseline_finish": f.baseline_finish.max() if has(f, "baseline_finish") else pd.NaT,
         "forecast_finish": f.forecast_finish.max() if has(f, "forecast_finish") else pd.NaT}
    h["slip_days"] = (h["forecast_finish"] - h["baseline_finish"]).days \
        if pd.notna(h["forecast_finish"]) and pd.notna(h["baseline_finish"]) else None
    e = evm(f)
    h["spi"], h["cpi"] = (e["spi"], e["cpi"]) if e else (np.nan, np.nan)
    return h


def rag(variance):
    if variance != variance:
        return "No data", "#94A3B8"
    if variance < -2:
        return "Behind", "#DC2626"
    if variance < 0:
        return "Watch", "#F59E0B"
    return "On / ahead", "#16A34A"


def narrative(h, prev=None):
    if h["actual"] != h["actual"]:
        return "Progress % could not be read from this file."
    s = f"Actual progress is {h['actual']:.1f}%"
    if h["planned"] == h["planned"]:
        s += f" against {h['planned']:.1f}% planned ({h['variance']:+.1f} points)"
    s += " at the data date."
    if h["slip_days"] is not None:
        if h["slip_days"] == 0:
            s += " Forecast finish equals the baseline finish."
        else:
            s += f" Forecast finish is {abs(h['slip_days'])} days {'later' if h['slip_days'] > 0 else 'earlier'} than baseline."
    s += f" {h['delayed']} open activities are forecast late and {h['critical']} open activities are critical."
    if prev is not None and prev.get("actual") == prev.get("actual") and prev.get("actual") is not None:
        s += f" Since the previous snapshot actual progress moved {h['actual'] - prev['actual']:+.1f} points."
    return s


# ---------------------------------------------------------------- S-curve
def _grid(f, dd):
    lo = f["baseline_start"].min()
    hi = max([x for x in (f["baseline_finish"].max(), f["forecast_finish"].max(), pd.Timestamp(dd)) if pd.notna(x)])
    freq = "M" if (hi - lo).days < 3000 else "Q"
    pts = pd.period_range(lo, hi, freq=freq).to_timestamp(how="end").normalize()
    return sorted(set(pts) | {lo.normalize(), pd.Timestamp(dd).normalize()})


def _planned_at(f, m):
    p = planned_pct(f, m)
    d = pd.DataFrame({"w": f["weight"], "p": p}).dropna()
    return float((d.w * d.p).sum() / d.w.sum()) if d.w.sum() > 0 else np.nan


def _actual_at(f, m, dd):
    """Approximate actual % at an earlier date from actual start/finish dates."""
    done = f.status_bucket.eq("Completed")
    start = f["actual_start"] if "actual_start" in f else pd.Series(pd.NaT, index=f.index)
    end = f["actual_finish"].where(f["actual_finish"].notna(), f["forecast_finish"]) if "actual_finish" in f \
        else f["forecast_finish"]
    end = end.where(done, pd.Timestamp(dd))
    target = f["actual_pct"]
    span = (end - start).dt.total_seconds()
    frac = ((m - start).dt.total_seconds() / span.where(span > 0)).clip(0, 1)
    frac = frac.where(start.notna() & (span > 0), (end <= m).astype(float))
    d = pd.DataFrame({"w": f["weight"], "p": target * frac}).dropna()
    return float((d.w * d.p).sum() / d.w.sum()) if d.w.sum() > 0 else np.nan


def scurve(f, dd):
    if not (has(f, "baseline_start") and has(f, "baseline_finish")):
        return pd.DataFrame()
    dd = pd.Timestamp(dd)
    rows = []
    for m in _grid(f, dd):
        rows.append({"Date": m, "Planned %": _planned_at(f, m),
                     "Actual % (reconstructed)": _actual_at(f, m, dd) if m <= dd else np.nan})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- compare two snapshots
def compare(old, new):
    """Per-activity change between an older and a newer snapshot."""
    cols = ["activity_id", "actual_pct", "total_float", "forecast_finish", "status_bucket"]
    a = old[[c for c in cols if c in old]].drop_duplicates("activity_id")
    b = new[[c for c in cols + ["activity_name", "wbs"] if c in new]].drop_duplicates("activity_id")
    m = b.merge(a, on="activity_id", how="left", suffixes=("", "_old"))
    m["progress_change"] = m["actual_pct"] - m.get("actual_pct_old")
    if "total_float" in m:
        m["float_change"] = m["total_float"] - m["total_float_old"]
    m["finish_shift_days"] = (m["forecast_finish"] - m["forecast_finish_old"]).dt.days
    m["new_activity"] = m["actual_pct_old"].isna()
    return m
