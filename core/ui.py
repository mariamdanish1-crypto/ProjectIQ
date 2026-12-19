"""Look and feel: CSS, KPI cards, chart styling, tables."""
import html
import os

import pandas as pd
import streamlit as st

PLANNED, ACTUAL = "#94A3B8", "#2563EB"
GOOD, WARN, BAD = "#16A34A", "#F59E0B", "#DC2626"
STATUS_COLORS = {"Completed": GOOD, "In Progress": ACTUAL, "Not Started": "#CBD5E1"}
_NEW = tuple(int(x) for x in st.__version__.split(".")[:2]) >= (1, 50)


def secret(name, default=None):
    try:
        v = st.secrets.get(name)
    except Exception:
        v = None
    return v or os.environ.get(name) or default


CSS = """
<style>
.block-container{padding-top:1.4rem;max-width:1400px}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:4px 0 14px}
.kpi{border:1px solid rgba(128,128,128,.25);background:rgba(128,128,128,.07);border-radius:14px;padding:13px 16px}
.kpi .l{font-size:.70rem;letter-spacing:.07em;text-transform:uppercase;opacity:.65}
.kpi .v{font-size:1.55rem;font-weight:700;line-height:1.25}
.kpi.hero .v{font-size:2.1rem}
.kpi .s{font-size:.8rem;opacity:.75}
.bar{height:6px;border-radius:99px;background:rgba(128,128,128,.25);margin-top:8px;overflow:hidden}
.bar>div{height:100%;border-radius:99px}
.pill{display:inline-block;padding:3px 12px;border-radius:99px;font-size:.78rem;font-weight:600;color:#fff}
.hdr{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-bottom:2px}
.hdr h2{margin:0;padding:0;font-size:1.6rem}
.cap{opacity:.7;font-size:.85rem;margin-bottom:10px}
.note{border-left:4px solid #2563EB;background:rgba(37,99,235,.08);padding:10px 14px;border-radius:6px;margin:6px 0 12px}
@media (max-width:640px){.kpi .v{font-size:1.25rem}.kpi.hero .v{font-size:1.6rem}.hdr h2{font-size:1.25rem}}
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def e(x):
    return html.escape(str(x))


def pill(text, color):
    return f'<span class="pill" style="background:{color}">{e(text)}</span>'


def header(title, pill_text, pill_color, caption):
    st.markdown(f'<div class="hdr"><h2>{e(title)}</h2>{pill(pill_text, pill_color)}</div>'
                f'<div class="cap">{e(caption)}</div>', unsafe_allow_html=True)


def kpis(items):
    cards = []
    for it in items:
        bar = ""
        if it.get("bar") is not None and it["bar"] == it["bar"]:
            w = max(0, min(100, it["bar"]))
            bar = f'<div class="bar"><div style="width:{w:.0f}%;background:{it.get("color", ACTUAL)}"></div></div>'
        sub = f'<div class="s">{e(it["sub"])}</div>' if it.get("sub") else ""
        col = f' style="color:{it["color"]}"' if it.get("tint") else ""
        cards.append(f'<div class="kpi{" hero" if it.get("hero") else ""}"><div class="l">{e(it["label"])}</div>'
                     f'<div class="v"{col}>{e(it["value"])}</div>{sub}{bar}</div>')
    st.markdown('<div class="kpi-grid">' + "".join(cards) + "</div>", unsafe_allow_html=True)


def note(text):
    st.markdown(f'<div class="note">{e(text)}</div>', unsafe_allow_html=True)


def fmt_pct(v, d=1):
    return f"{v:.{d}f}%" if v is not None and v == v else "n/a"


def fmt_date(v):
    return v.strftime("%d %b %Y") if pd.notna(v) else "n/a"


def style_fig(fig, height=360):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", legend=dict(orientation="h", y=1.12, x=0),
                      font=dict(size=13))
    fig.update_xaxes(gridcolor="rgba(128,128,128,.2)")
    fig.update_yaxes(gridcolor="rgba(128,128,128,.2)")
    return fig


def chart(fig, key):
    if _NEW:
        st.plotly_chart(fig, width="stretch", key=key)
    else:
        st.plotly_chart(fig, use_container_width=True, key=key)


LABELS = {"activity_id": "Activity ID", "activity_name": "Activity", "wbs": "WBS", "sub_wbs": "Sub-WBS",
          "finish_variance_days": "Slip (d)", "total_float": "Float (d)", "actual_pct": "Actual %",
          "planned_pct": "Planned %", "forecast_finish": "Forecast finish", "baseline_finish": "Baseline finish",
          "baseline_start": "Baseline start", "start": "Start", "finish": "Finish", "status_bucket": "Status",
          "progress_change": "Progress Δ (pts)", "float_change": "Float Δ (d)", "finish_shift_days": "Finish shift (d)",
          "original_duration": "Orig. dur (d)", "discipline": "Discipline", "resource": "Resource"}
DATES = {"forecast_finish", "baseline_finish", "baseline_start", "start", "finish", "actual_start", "actual_finish"}


def _cfg(cols):
    cc, C = {}, st.column_config
    for k in cols:
        lab = LABELS.get(k, k)
        if k in DATES:
            cc[k] = C.DateColumn(lab, format="DD MMM YYYY")
        elif k in ("actual_pct", "planned_pct", "Planned %", "Actual %"):
            cc[k] = C.ProgressColumn(lab, min_value=0, max_value=100, format="%.0f%%")
        elif k in ("Variance %", "progress_change"):
            cc[k] = C.NumberColumn(lab, format="%+.1f")
        elif k in ("total_float", "finish_variance_days", "float_change", "finish_shift_days", "original_duration"):
            cc[k] = C.NumberColumn(lab, format="%.0f")
        else:
            cc[k] = C.Column(lab)
    return cc


def table(df, cols=None, height=None, all_cols_expander=False):
    if df is None or len(df) == 0:
        st.caption("Nothing to show.")
        return
    cols = [c for c in (cols or list(df.columns)) if c in df.columns]
    kw = dict(hide_index=True, column_config=_cfg(cols))
    if height:
        kw["height"] = height
    if _NEW:
        st.dataframe(df[cols], width="stretch", **kw)
    else:
        st.dataframe(df[cols], use_container_width=True, **kw)
    if all_cols_expander:
        with st.expander("Show all columns"):
            st.dataframe(df, hide_index=True)
