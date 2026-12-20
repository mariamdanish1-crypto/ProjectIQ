"""Schedule file readers: Primavera P6 XER and Microsoft Project XML.
Besides the activity columns the rest of the app already used, the XER reader now also extracts:
project name and data date, the WBS hierarchy, activity codes and resource assignments."""
import csv
import json
import re
import xml.etree.ElementTree as ET

import pandas as pd


def _date(v):
    if not v or str(v).strip() in ("", "None", "null"):
        return None
    try:
        d = pd.to_datetime(v, errors="coerce")
        return None if pd.isna(d) else d.date().isoformat()
    except Exception:
        return None


def _num(v):
    try:
        if v is None or str(v).strip() == "":
            return None
        return float(str(v).replace("%", ""))
    except Exception:
        return None


def _pct(v):
    n = _num(v)
    if n is None:
        return None
    return n * 100 if 0 <= n <= 1 else n


def parse_schedule(blob, filename):
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "xer":
        return parse_xer(blob)
    if ext == "xml":
        return parse_msp_xml(blob)
    raise ValueError("Unsupported format. Use .xer or .xml.")


# ----------------------------------------------------------------------------- XER
def _read_xer_tables(blob):
    text = blob.decode("utf-8", errors="replace") if isinstance(blob, (bytes, bytearray)) else str(blob)
    tables, current, fields = {}, None, []
    for line in text.splitlines():
        if line.startswith("%T\t"):
            current = line.split("\t", 1)[1].strip()
            tables[current] = []
        elif line.startswith("%F\t"):
            fields = line.split("\t")[1:]
        elif line.startswith("%R\t") and current:
            vals = next(csv.reader([line[3:]], delimiter="\t", quotechar='"'))
            vals += [""] * (len(fields) - len(vals))
            tables[current].append(dict(zip(fields, vals)))
    return tables


def _clean_code_name(s):
    return re.sub(r"[^A-Za-z0-9 _&/-]", "", str(s)).strip()[:40] or "Code"


def parse_xer(blob):
    tables = _read_xer_tables(blob)
    tasks = [t for t in tables.get("TASK", []) if not (t.get("delete_date") or "").strip()]
    if not tasks:
        raise ValueError("No activities (TASK table) found in this XER file.")

    # --- choose the project when the file holds several
    proj_rows = {p.get("proj_id"): p for p in tables.get("PROJECT", [])}
    counts = pd.Series([t.get("proj_id") for t in tasks]).value_counts()
    proj_id = counts.index[0]
    if len(counts) > 1:
        tasks = [t for t in tasks if t.get("proj_id") == proj_id]
    prow = proj_rows.get(proj_id, {})

    # --- WBS hierarchy
    wbs = {w.get("wbs_id"): w for w in tables.get("PROJWBS", []) if w.get("proj_id") in (proj_id, None, "")}

    def path_of(wid):
        names, seen = [], set()
        while wid and wid in wbs and wid not in seen:
            seen.add(wid)
            w = wbs[wid]
            names.append((w.get("wbs_name") or w.get("wbs_short_name") or wid, (w.get("proj_node_flag") or "").upper() == "Y"))
            wid = w.get("parent_wbs_id")
        names.reverse()
        if names and names[0][1]:        # drop the project root node
            names = names[1:]
        return [n for n, _ in names]

    root = next((w for w in wbs.values() if (w.get("proj_node_flag") or "").upper() == "Y"), None)
    project_name = (root.get("wbs_name") if root else None) or prow.get("proj_short_name") or "Imported project"
    data_date = _date(prow.get("last_recalc_date") or prow.get("sum_data_date") or prow.get("next_data_date"))

    # --- activity codes
    ctype = {r["actv_code_type_id"]: r.get("actv_code_type") for r in tables.get("ACTVTYPE", [])}
    ccode = {r["actv_code_id"]: (r.get("short_name") or r.get("actv_code_name")) for r in tables.get("ACTVCODE", [])}
    task_codes = {}
    for r in tables.get("TASKACTV", []):
        tname = ctype.get(r.get("actv_code_type_id"))
        val = ccode.get(r.get("actv_code_id"))
        if tname and val:
            task_codes.setdefault(r.get("task_id"), {})[_clean_code_name(tname)] = val
    code_types = sorted({k for v in task_codes.values() for k in v})[:8]

    # --- resources
    rsrc = {r["rsrc_id"]: r for r in tables.get("RSRC", [])}
    tmap = {"RT_Labor": "Labor", "RT_Equip": "Equipment", "RT_Mat": "Material"}
    task_res = {}
    for r in tables.get("TASKRSRC", []):
        info = rsrc.get(r.get("rsrc_id"), {})
        b = _num(r.get("target_qty")) or 0.0
        a = (_num(r.get("act_reg_qty")) or 0.0) + (_num(r.get("act_ot_qty")) or 0.0)
        task_res.setdefault(r.get("task_id"), []).append({
            "r": info.get("rsrc_name") or info.get("rsrc_short_name") or r.get("rsrc_id"),
            "t": tmap.get(info.get("rsrc_type"), "Other"), "b": round(b, 2), "a": round(a, 2)})

    out = []
    for t in tasks:
        status = {"TK_NotStart": "Not Started", "TK_Active": "In Progress", "TK_Complete": "Completed"}.get(t.get("status_code"), t.get("status_code") or "Unknown")
        phys, dur = _pct(t.get("phys_complete_pct")), _pct(t.get("complete_pct"))
        target_dur, remain, tfloat = _num(t.get("target_drtn_hr_cnt")), _num(t.get("remain_drtn_hr_cnt")), _num(t.get("total_float_hr_cnt"))
        path = path_of(t.get("wbs_id"))
        res = task_res.get(t.get("task_id"), [])
        row = {
            "activity_id": t.get("task_code") or t.get("task_id"),
            "wbs": path[-1] if path else (wbs.get(t.get("wbs_id"), {}).get("wbs_name") or t.get("wbs_id")),
            "wbs_l1": path[0] if path else None, "wbs_l2": path[1] if len(path) > 1 else None, "wbs_path": " > ".join(path) if path else None,
            "activity_name": t.get("task_name"), "status": status,
            "start": _date(t.get("target_start_date")), "finish": _date(t.get("target_end_date")),
            "actual_start": _date(t.get("act_start_date")), "actual_finish": _date(t.get("act_end_date")),
            "baseline_start": _date(t.get("target_start_date")), "baseline_finish": _date(t.get("target_end_date")),
            "original_duration": target_dur / 8 if target_dur is not None else None,
            "remaining_duration": remain / 8 if remain is not None else None,
            "duration_pct": dur, "physical_pct": phys,
            "total_float_days": tfloat / 8 if tfloat is not None else None,
            "is_critical": (tfloat is not None and tfloat <= 0),
            "resource_name": ", ".join(dict.fromkeys(x["r"] for x in res))[:120] if res else None,
            "res_json": json.dumps(res) if res else None,
        }
        for ct in code_types:
            row["code__" + ct] = task_codes.get(t.get("task_id"), {}).get(ct)
        out.append(row)
    df = pd.DataFrame(out)
    meta = {"source_type": "Primavera P6 XER", "project_name": project_name, "data_date": data_date,
            "tables_detected": list(tables.keys()), "code_types": code_types, "has_resources": bool(task_res), "has_wbs_levels": bool(root or wbs),
            "parser_note": "Baseline fields are the target dates stored in the XER; confirm the source's baseline configuration."}
    return df, meta


# ----------------------------------------------------------------------------- MS Project XML
def parse_msp_xml(blob):
    root = ET.fromstring(blob)
    ns = {"m": "http://schemas.microsoft.com/project"}

    def get(el, tag):
        x = el.find(f"m:{tag}", ns)
        return x.text if x is not None else None

    def days(v):
        if not v:
            return None
        m = re.search(r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?", v)
        return None if not m else (float(m.group(1) or 0) + float(m.group(2) or 0) / 60) / 8

    tasks = [t for t in root.findall(".//m:Task", ns) if get(t, "UID") != "0"]
    names = {get(t, "OutlineNumber"): get(t, "Name") for t in tasks if (get(t, "Summary") or "") == "1"}
    has_leaf = any((get(t, "Summary") or "") != "1" for t in tasks)
    project_name = get(root, "Title") or get(root, "Name") or "Imported project"
    data_date = _date(get(root, "StatusDate") or get(root, "CurrentDate"))
    out = []
    for task in tasks:
        is_sum = (get(task, "Summary") or "") == "1"
        if is_sum and has_leaf:
            continue
        outline = get(task, "OutlineNumber") or ""
        parts = outline.split(".")
        l1 = names.get(parts[0]) if len(parts) > 1 else None
        l2 = names.get(".".join(parts[:2])) if len(parts) > 2 else None
        parent = names.get(".".join(parts[:-1])) if len(parts) > 1 else None
        pct, phys = _pct(get(task, "PercentComplete")), _pct(get(task, "PhysicalPercentComplete"))
        bs = bf = None
        bl = task.find("m:Baseline", ns)
        if bl is not None:
            bs, bf = get(bl, "Start"), get(bl, "Finish")
        slack = _num(get(task, "TotalSlack"))
        out.append({
            "activity_id": get(task, "ID") or get(task, "UID"), "wbs": parent or get(task, "WBS") or outline,
            "wbs_l1": l1, "wbs_l2": l2, "wbs_path": " > ".join(x for x in [l1, l2] if x) or None,
            "activity_name": get(task, "Name"),
            "status": "Completed" if pct is not None and pct >= 100 else ("In Progress" if pct and pct > 0 else "Not Started"),
            "start": _date(get(task, "Start")), "finish": _date(get(task, "Finish")),
            "actual_start": _date(get(task, "ActualStart")), "actual_finish": _date(get(task, "ActualFinish")),
            "baseline_start": _date(bs), "baseline_finish": _date(bf),
            "original_duration": days(get(task, "Duration")), "remaining_duration": days(get(task, "RemainingDuration")),
            "duration_pct": pct, "physical_pct": phys,
            "total_float_days": slack / 480 if slack is not None else None,
            "is_critical": (get(task, "Critical") or "").lower() == "1" or (slack is not None and slack <= 0),
            "resource_name": None,
        })
    return pd.DataFrame(out), {"source_type": "Microsoft Project XML", "project_name": project_name, "data_date": data_date,
                               "has_resources": False, "has_wbs_levels": any(r["wbs_l1"] for r in out),
                               "parser_note": "MS Project XML: task fields and the first baseline are read. Resources and logic are not modelled."}
