"""Creates two fake P6 Excel exports (two reporting periods) so you can test the dashboard.
Run:  python make_sample_data.py
"""
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
n = 120
wbs = ["Civil", "Structural", "Mechanical", "Electrical", "Commissioning"]
start0 = pd.Timestamp("2026-01-05")


def build(data_date, speed):
    rows = []
    for i in range(n):
        w = wbs[i % len(wbs)]
        bs = start0 + pd.Timedelta(days=int(i * 1.2 + rng.integers(0, 6)))
        dur = int(rng.integers(5, 40))
        bf = bs + pd.Timedelta(days=dur)
        planned = np.clip((data_date - bs).days / dur, 0, 1)
        pct = float(np.clip(planned * speed + (rng.normal(0, 0.05) if planned > 0 else 0), 0, 1) * 100)
        if pct >= 99.5:
            pct = 100.0
        status = "Completed" if pct >= 100 else ("In Progress" if pct > 0 else "Not Started")
        a_s = bs + pd.Timedelta(days=int(rng.integers(0, 3))) if pct > 0 else pd.NaT
        a_f = min(bf + pd.Timedelta(days=int(rng.integers(-2, 4))), data_date) if pct >= 100 else pd.NaT
        slip = int(rng.integers(0, 12)) if pct < 100 else 0
        rows.append({
            "Activity ID": f"A{1000 + i}", "Activity Name": f"{w} task {i}", "WBS": w, "Sub-WBS": f"{w}-{i % 3 + 1}",
            "Discipline": w, "Resource": ["Crew A", "Crew B", "Crew C"][i % 3], "Activity Status": status,
            "Original Duration": dur, "Baseline Start": bs, "Baseline Finish": bf, "Actual Start": a_s,
            "Actual Finish": a_f, "Start": a_s if pd.notna(a_s) else bs, "Finish": a_f if pd.notna(a_f) else bf + pd.Timedelta(days=slip),
            "Physical % Complete": round(pct, 1), "Total Float": int(rng.integers(-5, 40)) if pct < 100 else 0,
            "Budgeted Units": int(dur * 8 * rng.integers(1, 4)), "Actual Units": int(dur * 8 * planned * speed),
            "Budgeted Total Cost": float(dur * 900), "Actual Total Cost": float(dur * 900 * planned * speed * 1.05),
        })
    return pd.DataFrame(rows)


build(pd.Timestamp("2026-04-30"), 0.92).to_excel("sample_p6_period1.xlsx", index=False)
build(pd.Timestamp("2026-05-31"), 0.85).to_excel("sample_p6_period2.xlsx", index=False)
print("Created sample_p6_period1.xlsx (data date 30 Apr 2026) and sample_p6_period2.xlsx (31 May 2026)")
