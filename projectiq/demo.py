"""Synthetic demo projects (clearly labelled DEMO). They exist only so the app can be shown without confidential data."""
import json

import numpy as np
import pandas as pd

WBS = ["Engineering", "Procurement", "Civil Works", "Erection", "Commissioning"]
OFFSET = {"Engineering": 0, "Procurement": 30, "Civil Works": 60, "Erection": 120, "Commissioning": 200}
DISC = {"Engineering": "Engineering", "Procurement": "Procurement", "Civil Works": "Civil", "Erection": "Mechanical", "Commissioning": "Electrical"}
RES = {"Engineering": [("Design Engineer", "Labor")], "Procurement": [("Procurement Officer", "Labor"), ("Steel", "Material")],
       "Civil Works": [("Civil Crew", "Labor"), ("Excavator", "Equipment"), ("Concrete", "Material")],
       "Erection": [("Erection Crew", "Labor"), ("Crane", "Equipment")], "Commissioning": [("Commissioning Team", "Labor")]}
AREAS = ["Block A", "Block B", "Block C"]

PROJECTS = [
    dict(pid="D001", name="DEMO Substation Upgrade 132kV", category="Power", owner="National Grid Co.", department="Engineering", manager="A. Khan",
         stage="Execution", budget=12_500_000, spend=7_200_000, scope="Demo project", source="Primavera P6", start="2026-02-14", scale=1.0,
         snaps=[("2026-10-01", .93, 0), ("2026-10-31", .90, 3), ("2026-11-30", .87, 5)]),
    dict(pid="D002", name="DEMO Water Treatment Plant Phase 2", category="Infrastructure", owner="City Water Authority", department="Utilities", manager="S. Malik",
         stage="Execution", budget=8_400_000, spend=3_100_000, scope="Demo project", source="MS Project", start="2026-03-01", scale=1.0,
         snaps=[("2026-10-01", .85, 0), ("2026-10-31", .75, 8), ("2026-11-30", .68, 15)]),
    dict(pid="D003", name="DEMO Office Tower Fit-out", category="Buildings", owner="Metro Developers", department="Facilities", manager="R. Ahmed",
         stage="Handover", budget=9_800_000, spend=9_500_000, scope="Demo project", source="Primavera P6", start="2025-08-01", scale=.6,
         snaps=[("2026-03-31", 1.0, 0), ("2026-04-30", 1.0, 0), ("2026-05-31", 1.0, 0)]),
    dict(pid="D004", name="DEMO Solar Park 20MW", category="Energy", owner="GreenGen Ltd.", department="Renewables", manager="Z. Iqbal",
         stage="Initiation", budget=11_300_000, spend=0, scope="Demo project", source="Primavera P6", start="2027-03-01", scale=1.0,
         snaps=[("2026-10-01", 0, 0), ("2026-10-31", 0, 0), ("2026-11-30", 0, 0)]),
]


def _base(seed, start, scale, n_pkg=5):
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp(start)
    rows, i = [], 1
    for w in WBS:
        for k in range(n_pkg):
            bs = t0 + pd.Timedelta(days=int(OFFSET[w] * scale + k * 14 * scale + rng.integers(0, 8)))
            dur = int(rng.integers(35, 85) * scale) or 10
            rows.append(dict(i=i, w=w, k=k, bs=bs, bf=bs + pd.Timedelta(days=dur), dur=dur, fl=int(rng.integers(-4, 22)),
                             noise=float(rng.normal(0, 6)), ub=[int(rng.integers(200, 1400)) for _ in RES[w]]))
            i += 1
    return rows


def make_snapshot(seed, project, dd, perf, slip):
    """One schedule update (activity table with the same columns the file readers produce)."""
    rng = np.random.default_rng(seed + 7)
    dd = pd.Timestamp(dd)
    out = []
    for a in _base(seed, project["start"], project["scale"]):
        span = max((a["bf"] - a["bs"]).days, 1)
        planned = float(np.clip((dd - a["bs"]).days / span, 0, 1)) * 100
        pct = 0.0 if perf == 0 else float(np.clip(planned * perf + a["noise"] * (planned > 0) * (perf < 1), 0, 100))
        pct = 100.0 if (perf >= 1 and planned >= 100) or pct >= 99.5 else round(pct)
        s_slip = int(slip * 0.5) if pct < 100 else 0
        astart = a["bs"] + pd.Timedelta(days=int(rng.integers(0, 6))) if pct > 0 else None
        afin = min(dd, a["bf"] + pd.Timedelta(days=int(slip // 3))) if pct >= 100 else None
        if pct >= 100:
            fstart, ffin = astart, afin
        elif pct > 0:       # work in progress: the remaining work is scheduled after the data date
            fstart = astart
            ffin = max(a["bf"] + pd.Timedelta(days=int(slip)), dd + pd.Timedelta(days=int(np.ceil(a["dur"] * (100 - pct) / 100 * 1.1)) + 1))
        elif a["bs"] < dd:  # should have started but has not
            fstart = dd + pd.Timedelta(days=1)
            ffin = fstart + pd.Timedelta(days=a["dur"])
        else:
            fstart, ffin = a["bs"] + pd.Timedelta(days=s_slip), a["bf"] + pd.Timedelta(days=int(slip))
        flt = a["fl"] - int(slip // 4)
        res = [{"r": r, "t": t, "b": b, "a": round(b * pct / 100 * float(rng.uniform(.9, 1.15)), 1)} for (r, t), b in zip(RES[a["w"]], a["ub"])]
        pkg = f"Package {a['k'] + 1}"
        out.append({
            "activity_id": f"A{a['i'] * 10:04d}", "wbs": pkg, "wbs_l1": a["w"], "wbs_l2": pkg, "wbs_path": f"{a['w']} > {pkg}",
            "activity_name": f"{a['w']} {pkg.lower()}", "status": "Completed" if pct >= 100 else ("In Progress" if pct > 0 else "Not Started"),
            "start": fstart.strftime("%Y-%m-%d"), "finish": ffin.strftime("%Y-%m-%d"),
            "actual_start": astart.strftime("%Y-%m-%d") if astart is not None else None, "actual_finish": afin.strftime("%Y-%m-%d") if afin is not None else None,
            "baseline_start": a["bs"].strftime("%Y-%m-%d"), "baseline_finish": a["bf"].strftime("%Y-%m-%d"),
            "original_duration": a["dur"], "remaining_duration": round(a["dur"] * (100 - pct) / 100, 1),
            "duration_pct": pct, "physical_pct": pct, "total_float_days": flt, "is_critical": flt <= 0,
            "resource_name": ", ".join(r["r"] for r in res), "res_json": json.dumps(res),
            "code__Discipline": DISC[a["w"]], "code__Area": AREAS[a["k"] % 3],
        })
    return pd.DataFrame(out)
