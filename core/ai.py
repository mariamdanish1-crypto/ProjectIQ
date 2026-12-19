"""Groq-powered executive summary and chat. Only a small, summarised context is sent - never the full file."""
import json

import numpy as np
import pandas as pd

DEFAULT_MODEL = "llama-3.3-70b-versatile"
FAST_MODEL = "llama-3.1-8b-instant"

SYSTEM = (
    "You are a senior planning engineer reviewing a Primavera P6 schedule for a project manager. "
    "Use ONLY the JSON facts below. If something is not in the facts, say it is not available - "
    "never invent numbers, activity IDs, dates or causes. Percentages are weighted progress. "
    "Variance is actual minus planned, in percentage points (negative = behind). "
    "Be concise and practical. Use short paragraphs and bullet points.\n\nFACTS:\n"
)


def _r(v):
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else round(float(v), 2)
    if isinstance(v, (pd.Timestamp,)):
        return None if pd.isna(v) else v.strftime("%Y-%m-%d")
    if isinstance(v, (np.integer,)):
        return int(v)
    return v


def _rows(df, cols, n):
    cols = [c for c in cols if c in df]
    return [{c: _r(v) for c, v in row.items()} for row in df[cols].head(n).to_dict("records")]


def build_context(project, data_date, head, f, groups, history=None, include_names=False, health=None):
    names = ["activity_name"] if include_names else []
    cols = ["activity_id"] + names + ["wbs", "finish_variance_days", "total_float", "actual_pct"]
    delayed = f[f.delayed].sort_values("finish_variance_days", ascending=False)
    critical = f[f.critical].sort_values("total_float") if "total_float" in f else f.iloc[0:0]
    ctx = {
        "project": project, "data_date": str(pd.Timestamp(data_date).date()),
        "progress_metric": f["pct_metric"].iloc[0], "weighting": f["weight_basis"].iloc[0],
        "headline": {k: _r(v) for k, v in head.items()},
        "worst_groups": {k: _rows(g.head(4), ["Group", "Activities", "Planned %", "Actual %", "Variance %"], 4)
                         for k, g in groups.items() if len(g)},
        "top_delayed_open": _rows(delayed, cols, 8),
        "top_critical_open": _rows(critical, cols, 8),
        "health_checks": health or {},
    }
    if history is not None and len(history) > 1:
        h = history.tail(10)
        ctx["trend_by_data_date"] = _rows(h.assign(data_date=h["data_date"]),
                                          ["data_date", "planned_pct", "actual_pct", "spi", "cpi", "forecast_finish"], 10)
    return json.dumps(ctx, separators=(",", ":"), default=str)


def _client(api_key):
    from groq import Groq
    return Groq(api_key=api_key)


def _call(api_key, model, messages, max_tokens=900):
    try:
        r = _client(api_key).chat.completions.create(model=model, messages=messages, temperature=0.2,
                                                      max_tokens=max_tokens)
        return r.choices[0].message.content
    except Exception as e:  # network, auth, rate limit...
        msg = str(e)
        if "429" in msg or "rate" in msg.lower():
            return "Groq rate limit reached. Wait a minute, or switch to the faster model (llama-3.1-8b-instant)."
        if "401" in msg or "invalid" in msg.lower() and "key" in msg.lower():
            return "Groq rejected the API key. Check GROQ_API_KEY in your secrets."
        return f"AI request failed: {msg[:300]}"


def summarise(api_key, model, context):
    q = ("Write an executive summary with: 1) Overall status in two sentences. 2) The three biggest risks, each "
         "tied to a number or activity ID from the facts. 3) Up to five recommended actions. "
         "Keep it under 250 words.")
    return _call(api_key, model, [{"role": "system", "content": SYSTEM + context}, {"role": "user", "content": q}])


def chat(api_key, model, context, history, question):
    msgs = [{"role": "system", "content": SYSTEM + context}] + history[-6:] + [{"role": "user", "content": question}]
    return _call(api_key, model, msgs)
