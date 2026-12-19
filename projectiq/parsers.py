import csv, io, xml.etree.ElementTree as ET
import pandas as pd
from datetime import datetime

def _date(v):
    if not v or str(v).strip() in ("", "None", "null"): return None
    try: return pd.to_datetime(v, errors="coerce").date().isoformat() if not pd.isna(pd.to_datetime(v, errors="coerce")) else None
    except Exception: return None

def _num(v):
    try:
        if v is None or str(v).strip()=="": return None
        return float(str(v).replace("%",""))
    except Exception: return None

def _pct(v):
    n=_num(v)
    if n is None: return None
    return n*100 if 0 <= n <= 1 else n

def parse_schedule(blob, filename):
    ext=filename.lower().rsplit(".",1)[-1]
    if ext=="xer": return parse_xer(blob)
    if ext=="xml": return parse_msp_xml(blob)
    raise ValueError("Unsupported format. Use .xer or .xml.")

def parse_xer(blob):
    text=blob.decode("utf-8",errors="replace")
    lines=text.splitlines()
    tables={}; current=None; fields=[]
    for line in lines:
        if line.startswith("%T\t"):
            current=line.split("\t",1)[1].strip(); tables[current]=[]
        elif line.startswith("%F\t"):
            fields=line.split("\t")[1:]
        elif line.startswith("%R\t") and current:
            vals=next(csv.reader([line[3:]], delimiter="\t", quotechar='"'))
            vals += [""]*(len(fields)-len(vals))
            tables[current].append(dict(zip(fields,vals)))
    tasks=tables.get("TASK",[])
    wbs_map={r.get("wbs_id"):r.get("wbs_name") for r in tables.get("PROJWBS",[])}
    out=[]
    for t in tasks:
        if (t.get("delete_date") or "").strip(): continue
        status={"TK_NotStart":"Not Started","TK_Active":"In Progress","TK_Complete":"Completed"}.get(t.get("status_code"),t.get("status_code") or "Unknown")
        phys=_pct(t.get("phys_complete_pct"))
        dur=_pct(t.get("complete_pct"))
        target_dur=_num(t.get("target_drtn_hr_cnt"))
        remain=_num(t.get("remain_drtn_hr_cnt"))
        total_float=_num(t.get("total_float_hr_cnt"))
        out.append({
          "activity_id":t.get("task_code") or t.get("task_id"),"wbs":wbs_map.get(t.get("wbs_id"),t.get("wbs_id")),
          "activity_name":t.get("task_name"),"status":status,
          "start":_date(t.get("target_start_date")),"finish":_date(t.get("target_end_date")),
          "actual_start":_date(t.get("act_start_date")),"actual_finish":_date(t.get("act_end_date")),
          "baseline_start":_date(t.get("target_start_date")),"baseline_finish":_date(t.get("target_end_date")),
          "original_duration":target_dur/8 if target_dur is not None else None,
          "remaining_duration":remain/8 if remain is not None else None,
          "duration_pct":dur,"physical_pct":phys,
          "total_float_days":total_float/8 if total_float is not None else None,
          "is_critical": (total_float is not None and total_float <= 0),
          "resource_name":None
        })
    return pd.DataFrame(out), {"source_type":"Primavera P6 XER","tables_detected":list(tables.keys()),"parser_note":"P6 XER parser maps common TASK and PROJWBS fields. Baseline fields may represent target dates in the XER; confirm the source's baseline configuration."}

def parse_msp_xml(blob):
    root=ET.fromstring(blob)
    ns={"m":"http://schemas.microsoft.com/project"}
    def get(el,tag):
        x=el.find(f"m:{tag}",ns)
        return x.text if x is not None else None
    out=[]
    for task in root.findall(".//m:Task",ns):
        uid=get(task,"UID")
        if uid=="0": continue
        name=get(task,"Name")
        pct=_pct(get(task,"PercentComplete"))
        phys=_pct(get(task,"PhysicalPercentComplete"))
        dur=get(task,"Duration")
        rem=get(task,"RemainingDuration")
        base_start=base_finish=None
        baseline=task.find("m:Baseline",ns)
        if baseline is not None:
            base_start=get(baseline,"Start"); base_finish=get(baseline,"Finish")
        critical=(get(task,"Critical") or "").lower()=="1"
        slack=_num(get(task,"TotalSlack"))
        def days(v):
            if not v: return None
            import re
            m=re.search(r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?",v)
            if not m: return None
            return (float(m.group(1) or 0)+float(m.group(2) or 0)/60)/8
        out.append({
          "activity_id":get(task,"ID") or uid,"wbs":get(task,"WBS") or get(task,"OutlineNumber"),
          "activity_name":name,"status":"Completed" if pct is not None and pct>=100 else ("In Progress" if pct and pct>0 else "Not Started"),
          "start":_date(get(task,"Start")),"finish":_date(get(task,"Finish")),
          "actual_start":_date(get(task,"ActualStart")),"actual_finish":_date(get(task,"ActualFinish")),
          "baseline_start":_date(base_start),"baseline_finish":_date(base_finish),
          "original_duration":days(dur),"remaining_duration":days(rem),
          "duration_pct":pct,"physical_pct":phys,
          "total_float_days":days(get(task,"TotalSlack")) if False else (slack/480 if slack is not None else None),
          "is_critical":critical or (slack is not None and slack<=0),
          "resource_name":None
        })
    return pd.DataFrame(out), {"source_type":"Microsoft Project XML (MSPDI)","parser_note":"MS Project XML parser reads task-level fields and first baseline where present. Resource assignments and predecessor logic are not yet fully modelled."}
