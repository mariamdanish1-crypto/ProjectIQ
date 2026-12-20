"""AI summary for ProjectIQ using Groq.
Needs GROQ_API_KEY in Streamlit Secrets. Optional: GROQ_MODEL.
The AI only receives numbers calculated from the uploaded schedule."""
import os
import re
import requests
import pandas as pd
import streamlit as st

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-120b"
# If the model above is ever retired, the app asks Groq which models exist and picks the first of these.
PREFERRED = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile",
             "llama-3.1-8b-instant", "qwen/qwen3-32b"]
_chosen = {}

SYSTEM_PROMPT = (
    "You are a project controls assistant. Use ONLY the facts given to you. "
    "Never invent causes, costs, risks or dates. If something is not in the facts, say "
    "'not available in the uploaded schedule'. Write in simple English for a project manager. "
    "Use exactly these three headings in bold: **Overall status**, **What needs attention**, "
    "**Suggested next checks**. Overall status: 2-3 sentences. The other two: 3-5 short bullets each. "
    "Keep the whole answer under 220 words."
)


def _secret(name, default=None):
    try:
        v = st.secrets[name]
    except Exception:
        v = os.environ.get(name)
    return str(v).strip().strip('"').strip("'") if v else default


def _round(v, n=1):
    try:
        return None if v is None or pd.isna(v) else round(float(v), n)
    except Exception:
        return None


def _rows(df, n=10):
    out = []
    for _, r in df.head(n).iterrows():
        out.append({
            "activity_id": r.get("activity_id"),
            "name": r.get("activity_name"),
            "finish": str(r.get("finish"))[:10] if r.get("finish") is not None else None,
            "percent_complete": _round(r.get("actual_pct")),
            "total_float_days": _round(r.get("total_float_days")),
        })
    return out


def build_facts(project, latest, metrics, enriched):
    actual = pd.to_numeric(enriched.get("actual_pct"), errors="coerce") if "actual_pct" in enriched else pd.Series(dtype=float)
    is_late = enriched["is_late"].fillna(False).astype(bool) if "is_late" in enriched else pd.Series(False, index=enriched.index)
    is_crit = enriched["is_critical"].fillna(False).astype(bool) if "is_critical" in enriched else pd.Series(False, index=enriched.index)

    late = enriched[is_late]
    if "finish_dt" in late:
        late = late.sort_values("finish_dt")
    crit = enriched[is_crit & ~(actual.fillna(0) >= 100)]
    if "total_float_days" in crit:
        crit = crit.assign(_f=pd.to_numeric(crit["total_float_days"], errors="coerce")).sort_values("_f")

    return {
        "project_name": project.get("project_name"),
        "project_status": project.get("status"),
        "lifecycle_stage": project.get("stage"),
        "schedule_data_date": latest.get("data_date"),
        "total_activities": int(len(enriched)),
        "completed_activities": int((actual.fillna(0) >= 100).sum()),
        "late_activities_count": int(is_late.sum()),
        "critical_or_near_critical_open_count": int(len(crit)),
        "weighted_actual_progress_percent": _round(metrics.get("actual_progress")),
        "planned_progress_percent": _round(metrics.get("planned_progress")),
        "progress_variance_points": _round(metrics.get("progress_variance")),
        "progress_basis": metrics.get("progress_basis"),
        "forecast_finish": metrics.get("forecast_finish"),
        "baseline_finish": metrics.get("baseline_finish"),
        "finish_slip_days_vs_baseline": metrics.get("finish_slip_days"),
        "oldest_late_activities": _rows(late, 10),
        "critical_open_activities": _rows(crit, 10),
    }


def _available_models(key):
    r = requests.get("https://api.groq.com/openai/v1/models",
                     headers={"Authorization": f"Bearer {key}"}, timeout=30)
    if r.status_code != 200:
        return []
    return [m.get("id", "") for m in r.json().get("data", [])]


def _post(key, model, facts):
    body = {
        "model": model,
        "temperature": 0.2,
        "max_completion_tokens": 2000,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Facts from the uploaded schedule (JSON):\n" + str(facts)},
        ],
    }
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"   # keeps the answer fast and short
    return requests.post(GROQ_URL,
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         json=body, timeout=90)


def summarize_schedule(project, latest, metrics, enriched):
    key = _secret("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing in Streamlit Secrets.")
    facts = build_facts(project, latest, metrics, enriched)
    model = _chosen.get("model") or _secret("GROQ_MODEL", DEFAULT_MODEL)

    resp = _post(key, model, facts)
    if resp.status_code in (400, 404) and "model" in resp.text.lower():
        available = _available_models(key)
        pick = next((m for m in PREFERRED if m in available), None)
        if pick and pick != model:
            model = pick
            resp = _post(key, model, facts)
    if resp.status_code != 200:
        raise RuntimeError(f"Groq returned {resp.status_code}: {resp.text[:300]}")
    _chosen["model"] = model
    text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
    if not text:
        raise RuntimeError("Groq returned an empty answer. Please click the button again.")
    return text


# ---------------- Ask your schedule ----------------

ASK_PROMPT = (
    "You answer questions about ONE project schedule. Use ONLY the data given. "
    "The activity lists are samples capped at a maximum number of rows, so say so if your answer may be incomplete. "
    "Write dates as YYYY-MM-DD. Do not invent causes, costs or reasons. "
    "If the data does not contain the answer, reply exactly: 'This is not available in the uploaded schedule data.' "
    "Be short and clear: under 170 words, plain English, bullets only when listing activities."
)

_STOP = {"the", "and", "for", "are", "was", "were", "what", "which", "when", "where", "who", "how", "many", "much",
         "any", "all", "that", "this", "with", "from", "have", "has", "will", "next", "show", "list", "give", "tell",
         "about", "activities", "activity", "tasks", "task", "project", "schedule", "finish", "start", "days", "day",
         "month", "week", "critical", "late", "does", "did", "than", "into", "there", "their", "them", "can", "you"}


def _line(r):
    def d(v):
        try:
            return pd.to_datetime(v).strftime("%Y-%m-%d")
        except Exception:
            return "?"
    pct = _round(r.get("actual_pct"))
    fl = _round(r.get("total_float_days"))
    return (f"{r.get('activity_id')} | {str(r.get('activity_name'))[:70]} | start {d(r.get('start_dt', r.get('start')))} | "
            f"finish {d(r.get('finish_dt', r.get('finish')))} | {pct}% done | float {fl} | "
            f"critical {'Y' if r.get('is_critical') else 'N'} | late {'Y' if r.get('is_late') else 'N'}")


def build_question_context(question, project, latest, metrics, enriched):
    e = enriched
    facts = build_facts(project, latest, metrics, e)
    dd = pd.to_datetime(latest.get("data_date"), errors="coerce")
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0) if "actual_pct" in e else pd.Series(0, index=e.index)
    open_ = e[pct < 100]

    parts = ["FACTS (JSON):\n" + str(facts)]

    if pd.notna(dd) and "finish_dt" in e:
        soon = open_[(open_["finish_dt"] >= dd) & (open_["finish_dt"] <= dd + pd.Timedelta(days=60))].sort_values("finish_dt")
        parts.append(f"OPEN ACTIVITIES FINISHING IN THE 60 DAYS AFTER THE DATA DATE ({len(soon)} found, showing up to 25):\n" +
                     "\n".join(_line(r) for _, r in soon.head(25).iterrows()))
    if pd.notna(dd) and "start_dt" in e:
        starting = e[(pct == 0) & (e["start_dt"] >= dd) & (e["start_dt"] <= dd + pd.Timedelta(days=30))].sort_values("start_dt")
        parts.append(f"NOT-STARTED ACTIVITIES PLANNED TO START IN THE 30 DAYS AFTER THE DATA DATE ({len(starting)} found, showing up to 15):\n" +
                     "\n".join(_line(r) for _, r in starting.head(15).iterrows()))

    words = [w for w in re.findall(r"[A-Za-z0-9\-]{3,}", question.lower()) if w not in _STOP]
    if words:
        hay = (e.get("activity_name", pd.Series("", index=e.index)).astype(str) + " " +
               e.get("activity_id", pd.Series("", index=e.index)).astype(str) + " " +
               e.get("wbs", pd.Series("", index=e.index)).astype(str)).str.lower()
        mask = pd.Series(False, index=e.index)
        for w in words:
            mask |= hay.str.contains(re.escape(w), na=False)
        hit = e[mask]
        parts.append(f"ACTIVITIES WHOSE NAME, ID OR WBS MATCHES THE QUESTION WORDS ({len(hit)} found, showing up to 25):\n" +
                     "\n".join(_line(r) for _, r in hit.head(25).iterrows()))
    return "\n\n".join(parts)


def ask_schedule(question, project, latest, metrics, enriched):
    key = _secret("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing in Streamlit Secrets.")
    model = _secret("GROQ_MODEL", DEFAULT_MODEL)
    context = build_question_context(question, project, latest, metrics, enriched)
    resp = requests.post(
        GROQ_URL,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": model, "temperature": 0.1, "max_tokens": 500,
              "messages": [{"role": "system", "content": ASK_PROMPT},
                           {"role": "user", "content": f"QUESTION: {question}\n\n{context}"}]},
        timeout=60,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Groq returned {resp.status_code}: {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"].strip()
