"""AI summary for ProjectIQ using Groq.
Needs GROQ_API_KEY in Streamlit Secrets. Optional: GROQ_MODEL.
The AI only receives numbers calculated from the uploaded schedule."""
import os
import requests
import pandas as pd
import streamlit as st

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "llama-3.3-70b-versatile"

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
        "oldest_late_activities": _rows(late, 10),
        "critical_open_activities": _rows(crit, 10),
    }


def summarize_schedule(project, latest, metrics, enriched):
    key = _secret("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing in Streamlit Secrets.")
    model = _secret("GROQ_MODEL", DEFAULT_MODEL)
    facts = build_facts(project, latest, metrics, enriched)

    resp = requests.post(
        GROQ_URL,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "temperature": 0.2,
            "max_tokens": 600,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Facts from the uploaded schedule (JSON):\n" + str(facts)},
            ],
        },
        timeout=60,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Groq returned {resp.status_code}: {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"].strip()
