"""ProjectIQ Schedule Agent.

An AI agent that reviews a project schedule on its own:
  1. it decides which analysis tools to call (late activities, critical path, float, comparison...),
  2. it reads the tool results and keeps investigating,
  3. it writes a findings report,
  4. it DRAFTS risk and lesson records.
It can never save anything itself. A person must approve each draft (human in the loop).
"""
import json
import re
import time

import pandas as pd
import requests

from projectiq.ai import GROQ_URL, DEFAULT_MODEL, _secret, _line, _round, build_facts
from projectiq.compare import compare_uploads

MAX_STEPS = 7
MAX_RISK_DRAFTS = 3
MAX_LESSON_DRAFTS = 1
IMPACTS = ["Low", "Medium", "High", "Critical"]
PROBS = ["Low", "Medium", "High", "Not assessed"]
LESSON_CATS = ["Engineering & Technical", "Planning & Scheduling", "Procurement & Long-Lead Items", "Contractor & Consultant",
               "Scope & Cost", "Construction & Commissioning", "Handover", "Contractual & Stakeholder"]


class ToolUseFailed(Exception):
    pass


class Ctx:
    """Everything the tools are allowed to look at."""
    def __init__(self, project, latest, acts, enriched, metrics, prev=None, loader=None):
        self.project, self.latest, self.acts, self.e, self.m = project, latest, acts, enriched, metrics
        self.prev, self.loader = prev, loader
        self.drafts = []

    @property
    def pct(self):
        return pd.to_numeric(self.e["actual_pct"], errors="coerce").fillna(0) if "actual_pct" in self.e else pd.Series(0, index=self.e.index)

    def flag(self, col):
        return self.e[col].fillna(False).astype(bool) if col in self.e else pd.Series(False, index=self.e.index)


# ---------------------------------------------------------------- tools
def _rows(df, n):
    return "\n".join(_line(r) for _, r in df.head(int(n)).iterrows())


def _n(v, default=8, hi=15):
    try:
        return max(1, min(int(v), hi))
    except Exception:
        return default


def t_overview(ctx):
    f = build_facts(ctx.project, ctx.latest, ctx.m, ctx.e)
    f.pop("oldest_late_activities", None)
    f.pop("critical_open_activities", None)
    neg = int(((pd.to_numeric(ctx.e.get("total_float_days"), errors="coerce") < 0) & (ctx.pct < 100)).sum()) if "total_float_days" in ctx.e else None
    f["open_activities_with_negative_float"] = neg
    f["has_previous_update_to_compare"] = bool(ctx.prev)
    return "Schedule overview: " + json.dumps(f, default=str)


def t_late(ctx, limit=8):
    x = ctx.e[ctx.flag("is_late")]
    if "finish_dt" in x:
        x = x.sort_values("finish_dt")
    return f"{len(x)} late activities (finish date passed, not complete). Oldest {min(len(x), _n(limit))}:\n" + _rows(x, _n(limit))


def t_critical(ctx, limit=8):
    x = ctx.e[ctx.flag("is_critical") & (ctx.pct < 100)]
    if "total_float_days" in x:
        x = x.assign(_f=pd.to_numeric(x["total_float_days"], errors="coerce")).sort_values("_f")
    return f"{len(x)} critical or near-critical open activities. Lowest float first, showing {min(len(x), _n(limit))}:\n" + _rows(x, _n(limit))


def t_negative_float(ctx, limit=8):
    if "total_float_days" not in ctx.e:
        return "Float data is not available in this schedule."
    fl = pd.to_numeric(ctx.e["total_float_days"], errors="coerce")
    x = ctx.e[(fl < 0) & (ctx.pct < 100)].assign(_f=fl).sort_values("_f")
    return f"{len(x)} open activities with negative float (they cannot finish on time). Worst first, showing {min(len(x), _n(limit))}:\n" + _rows(x, _n(limit))


def t_upcoming(ctx, days=30):
    dd = pd.to_datetime(ctx.latest.get("data_date"), errors="coerce")
    d = _n(days, 30, 120)
    if pd.isna(dd) or "finish_dt" not in ctx.e:
        return "Dates are not available."
    x = ctx.e[(ctx.pct < 100) & (ctx.e["finish_dt"] >= dd) & (ctx.e["finish_dt"] <= dd + pd.Timedelta(days=d))].sort_values("finish_dt")
    return f"{len(x)} open activities finish within {d} days after the data date. Showing {min(len(x), 10)}:\n" + _rows(x, 10)


def t_search(ctx, keyword=""):
    k = str(keyword).strip().lower()
    if len(k) < 3:
        return "Give a keyword of at least 3 letters."
    hay = (ctx.e.get("activity_name", "").astype(str) + " " + ctx.e.get("activity_id", "").astype(str) + " " + ctx.e.get("wbs", "").astype(str)).str.lower()
    x = ctx.e[hay.str.contains(re.escape(k), na=False)]
    return f"{len(x)} activities match '{k}'. Showing {min(len(x), 10)}:\n" + _rows(x, 10)


def t_compare(ctx):
    if not ctx.prev or not ctx.loader:
        return "There is no earlier schedule update for this project, so no comparison is possible."
    old = ctx.loader(ctx.prev["upload_id"])
    measures, movers, notes = compare_uploads(old, ctx.prev["data_date"], ctx.acts, ctx.latest["data_date"])
    out = [f"Comparison: update with data date {ctx.prev['data_date']} (older) vs {ctx.latest['data_date']} (newer)"]
    out += [f"{r['Measure']}: {r['Older']} -> {r['Newer']} ({r['Change']})" for _, r in measures.iterrows()]
    out += notes
    if not movers.empty:
        mv = movers.copy()
        mv["_k"] = pd.to_numeric(mv["Finish moved (days)"], errors="coerce").abs().fillna(0)
        out.append("Biggest finish-date moves:")
        for _, r in mv.sort_values("_k", ascending=False).head(6).iterrows():
            out.append(f"{r['Activity ID']} | {str(r['Activity'])[:50]} | finish moved {r['Finish moved (days)']} days | progress {r['Progress change (pp)']} pp")
    return "\n".join(out)


def t_draft_risk(ctx, title="", description="", kind="Risk", impact="Medium", probability="Medium", mitigation=""):
    if sum(d["type"] == "risk" for d in ctx.drafts) >= MAX_RISK_DRAFTS:
        return f"Draft limit reached ({MAX_RISK_DRAFTS} risk drafts). Do not draft more."
    if not str(title).strip():
        return "A title is required."
    ctx.drafts.append({
        "type": "risk", "status": "pending", "title": str(title).strip()[:140], "description": str(description).strip()[:900],
        "kind": kind if kind in ("Risk", "Issue") else "Risk", "impact": impact if impact in IMPACTS else "Medium",
        "probability": probability if probability in PROBS else "Not assessed", "mitigation": str(mitigation).strip()[:700]})
    return "Risk draft created. It is NOT saved. A person must approve it first."


def t_draft_lesson(ctx, category="Planning & Scheduling", issue="", impact="", recommendation="", evidence=""):
    if sum(d["type"] == "lesson" for d in ctx.drafts) >= MAX_LESSON_DRAFTS:
        return f"Draft limit reached ({MAX_LESSON_DRAFTS} lesson draft). Do not draft more."
    if not str(issue).strip():
        return "An issue description is required."
    ctx.drafts.append({
        "type": "lesson", "status": "pending", "category": category if category in LESSON_CATS else "Planning & Scheduling",
        "issue": str(issue).strip()[:700], "impact": str(impact).strip()[:500], "recommendation": str(recommendation).strip()[:700],
        "evidence": str(evidence).strip()[:300]})
    return "Lesson draft created. It is NOT saved. A person must approve it first."


TOOL_FUNCS = {"get_schedule_overview": t_overview, "get_late_activities": t_late, "get_critical_open_activities": t_critical,
              "get_negative_float_activities": t_negative_float, "get_upcoming_finishes": t_upcoming, "search_activities": t_search,
              "compare_with_previous_update": t_compare, "draft_risk": t_draft_risk, "draft_lesson": t_draft_lesson}


def _fn(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": req or []}}}


TOOLS = [
    _fn("get_schedule_overview", "Progress numbers, counts, forecast and baseline finish. Call this first."),
    _fn("get_late_activities", "Activities whose finish date has passed but are not complete.", {"limit": {"type": "integer"}}),
    _fn("get_critical_open_activities", "Critical or near-critical activities still open, lowest float first.", {"limit": {"type": "integer"}}),
    _fn("get_negative_float_activities", "Open activities with negative float.", {"limit": {"type": "integer"}}),
    _fn("get_upcoming_finishes", "Open activities finishing in the next N days after the data date.", {"days": {"type": "integer"}}),
    _fn("search_activities", "Find activities by keyword in name, ID or WBS.", {"keyword": {"type": "string"}}, ["keyword"]),
    _fn("compare_with_previous_update", "Compare this schedule update with the previous one (progress, forecast, moved dates)."),
    _fn("draft_risk", "Draft a risk or issue for human approval. Max 3. Use only evidence from tools.",
        {"title": {"type": "string"}, "description": {"type": "string"}, "kind": {"type": "string", "enum": ["Risk", "Issue"]},
         "impact": {"type": "string", "enum": IMPACTS}, "probability": {"type": "string", "enum": PROBS}, "mitigation": {"type": "string"}},
        ["title", "description", "mitigation"]),
    _fn("draft_lesson", "Draft one lesson learned for human approval. Use only evidence from tools.",
        {"category": {"type": "string", "enum": LESSON_CATS}, "issue": {"type": "string"}, "impact": {"type": "string"},
         "recommendation": {"type": "string"}, "evidence": {"type": "string"}}, ["issue", "recommendation"]),
]

SYSTEM = (
    "You are the ProjectIQ Schedule Agent, a project controls analyst. Goal: review one project's latest schedule and prepare "
    "management actions. Work like this: call get_schedule_overview first; then decide for yourself which other tools to call "
    "to investigate what you find (late work, critical path, negative float, upcoming finishes, comparison with the previous update); "
    "then draft at most 3 risks with draft_risk and at most 1 lesson with draft_lesson, only for issues backed by numbers from the tools; "
    "finally write the report. Rules: use ONLY data returned by tools; never invent causes, costs or dates; do not state a root cause; "
    "you cannot save anything, drafts need human approval. Final report format, under 220 words: **Findings** (3-5 bullets with numbers), "
    "**Recommended actions** (3-5 bullets), **Drafts created** (one line saying how many risks and lessons await approval)."
)


# ---------------------------------------------------------------- model calls
def _retry_after(resp):
    try:
        return float(resp.headers.get("retry-after"))
    except Exception:
        m = re.search(r"try again in ([0-9.]+)s", resp.text)
        return float(m.group(1)) + 1 if m else 8.0


def _chat(messages, tools=None, json_mode=False, max_tokens=700):
    key = _secret("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing in Streamlit Secrets.")
    payload = {"model": _secret("GROQ_MODEL", DEFAULT_MODEL), "temperature": 0.2, "max_tokens": max_tokens, "messages": messages}
    if tools:
        payload["tools"], payload["tool_choice"] = tools, "auto"
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    for attempt in range(3):
        r = requests.post(GROQ_URL, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload, timeout=90)
        if r.status_code == 429 and attempt < 2:
            time.sleep(min(_retry_after(r), 30))
            continue
        if r.status_code == 400 and "tool_use_failed" in r.text:
            raise ToolUseFailed(r.text[:200])
        if r.status_code != 200:
            raise RuntimeError(f"Groq returned {r.status_code}: {r.text[:300]}")
        return r.json()["choices"][0]["message"]


def _run_tool(ctx, name, args):
    fn = TOOL_FUNCS.get(name)
    if not fn:
        return f"Unknown tool {name}."
    try:
        return str(fn(ctx, **{k: v for k, v in (args or {}).items()}))[:2200]
    except TypeError:
        try:
            return str(fn(ctx))[:2200]
        except Exception as ex:
            return f"Tool error: {ex}"
    except Exception as ex:
        return f"Tool error: {ex}"


def _first_line(s, n=150):
    s = str(s).strip().splitlines()[0] if str(s).strip() else ""
    return s if len(s) <= n else s[: n - 3] + "..."


# ---------------------------------------------------------------- the agent
def run_agent(ctx, on_step=None):
    """Runs the agent. Returns dict(report, trace, drafts, mode)."""
    trace = []

    def log(kind, title, detail=""):
        entry = {"kind": kind, "title": title, "detail": detail}
        trace.append(entry)
        if on_step:
            on_step(entry)

    log("info", "Observe", f"Loaded the latest schedule ({len(ctx.e)} activities, data date {ctx.latest.get('data_date')}).")
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Review project {ctx.project.get('project_id')} - {ctx.project.get('project_name')}. Data date {ctx.latest.get('data_date')}."}]
    final, mode = None, "agent"
    try:
        for _ in range(MAX_STEPS):
            msg = _chat(messages, tools=TOOLS)
            calls = msg.get("tool_calls") or []
            if not calls:
                final = (msg.get("content") or "").strip()
                break
            messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except Exception:
                    args = {}
                result = _run_tool(ctx, name, args)
                shown = ", ".join(f"{k}={v}" for k, v in args.items() if k not in ("description", "mitigation", "issue", "recommendation", "impact", "evidence"))
                kind = "draft" if name.startswith("draft_") else "tool"
                log(kind, f"{'Draft' if kind == 'draft' else 'Tool'}: {name}({shown[:70]})", _first_line(result))
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
        if final is None:
            messages.append({"role": "user", "content": "Write the final report now, in the required format."})
            final = (_chat(messages)["content"] or "").strip()
        log("info", "Report", "Findings and recommended actions written.")
    except ToolUseFailed:
        mode = "guided"
        log("info", "Switched to guided mode", "The model could not format a tool call, so the app runs the same checks in a fixed order.")
        final = _guided(ctx, log)
    return {"report": final, "trace": trace, "drafts": ctx.drafts, "mode": mode}


def _guided(ctx, log):
    """Fallback: run the checks in a fixed order, then ask the model for a report and drafts as JSON."""
    parts = []
    for label, fn in [("get_schedule_overview", t_overview), ("get_late_activities", t_late), ("get_critical_open_activities", t_critical),
                      ("get_negative_float_activities", t_negative_float), ("get_upcoming_finishes", t_upcoming), ("compare_with_previous_update", t_compare)]:
        out = fn(ctx)
        log("tool", f"Tool: {label}()", _first_line(out))
        parts.append(f"## {label}\n{out}")
    prompt = ("Using ONLY the data below, return JSON with keys: report (markdown, under 220 words, with the bold headings Findings, Recommended actions, "
              "Drafts created), risks (list of up to 3 objects with title, description, kind, impact, probability, mitigation), "
              "lessons (list of up to 1 object with category, issue, impact, recommendation, evidence). Never invent facts or root causes.\n\n" + "\n\n".join(parts))
    msg = _chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}], json_mode=True, max_tokens=1100)
    text = msg.get("content") or ""
    try:
        data = json.loads(text)
    except Exception:
        return text
    for r in (data.get("risks") or [])[:MAX_RISK_DRAFTS]:
        if isinstance(r, dict):
            log("draft", "Draft: draft_risk", t_draft_risk(ctx, **{k: r.get(k) for k in ("title", "description", "kind", "impact", "probability", "mitigation") if r.get(k) is not None}))
    for r in (data.get("lessons") or [])[:MAX_LESSON_DRAFTS]:
        if isinstance(r, dict):
            log("draft", "Draft: draft_lesson", t_draft_lesson(ctx, **{k: r.get(k) for k in ("category", "issue", "impact", "recommendation", "evidence") if r.get(k) is not None}))
    log("info", "Report", "Findings and recommended actions written.")
    rep = data.get("report")
    return rep if isinstance(rep, str) else json.dumps(rep, indent=1)
