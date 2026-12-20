"""Charts (light theme): where we planned to be, where we are, where we are going, plus supporting views."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go

TEAL, INDIGO, AMBER, GREEN, RED, GREY, NAVY = "#0F9D8A", "#4F46E5", "#F59E0B", "#16A34A", "#DC2626", "#9CA3AF", "#1E1B4B"
CFG = {"displayModeBar": False}


def _style(fig, height=360, legend=True):
    fig.update_layout(
        template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=NAVY, size=12), height=height, margin=dict(t=44, b=10, l=10, r=10),
        legend=dict(orientation="h", yanchor="top", y=-0.14, x=0, title_text="") if legend else None, showlegend=legend)
    fig.update_xaxes(gridcolor="#E5E7EB", zeroline=False)
    fig.update_yaxes(gridcolor="#E5E7EB", zeroline=False)
    return fig


def empty(title, msg):
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False, font=dict(color=GREY, size=13))
    fig.update_layout(title=dict(text=title, font=dict(size=15)), xaxis=dict(visible=False), yaxis=dict(visible=False))
    return _style(fig, 260, legend=False)


def _d(s):
    return pd.to_datetime(s, errors="coerce")


# ------------------------------------------------------------------ curves
def _frac(t, a, b):
    span = np.where((b - a) <= 0, 1.0, b - a)
    f = np.clip((t - a) / span, 0, 1)
    return np.where(t >= b, 1.0, f)


EPOCH = pd.Timestamp("1970-01-01")


def _days(s):
    return ((_d(s) - EPOCH).dt.total_seconds() / 86400).to_numpy(float)


def curves_at(e, data_date, t):
    """Cumulative weighted progress (%) at each day in t: baseline plan, actual to date, forecast."""
    dd = _d(data_date)
    dd_d = (dd - EPOCH).total_seconds() / 86400
    w_all = pd.to_numeric(e.get("weight", 1.0), errors="coerce").fillna(0).to_numpy(float)
    bs, bf = _days(e["baseline_start_dt"]), _days(e["baseline_finish_dt"])
    st_, fi = _days(e["start_dt"]), _days(e["finish_dt"])
    as_, af = _days(e["actual_start_dt"]), _days(e["actual_finish_dt"])
    p = pd.to_numeric(e["actual_pct"], errors="coerce").to_numpy(float)
    T = np.asarray(t, float)[:, None]
    n = T.shape[0]
    base = np.full(n, np.nan)
    okb = ~np.isnan(bs) & ~np.isnan(bf) & (bf >= bs) & (w_all > 0)
    if okb.any():
        base = (_frac(T, bs[okb][None, :], bf[okb][None, :]) * w_all[okb][None, :]).sum(1) / w_all[okb].sum() * 100
    actual, fcst = np.full(n, np.nan), np.full(n, np.nan)
    oka = ~np.isnan(p) & (w_all > 0)
    if oka.any():
        pa, wa = p[oka], w_all[oka]
        s = np.where(~np.isnan(as_[oka]), as_[oka], np.where(~np.isnan(st_[oka]), st_[oka], dd_d))
        end = np.where((pa >= 100) & ~np.isnan(af[oka]), af[oka], dd_d)
        end = np.maximum(end, s + 1e-6)
        fr = np.clip((T - s[None, :]) / (end - s)[None, :], 0, 1)
        fr = np.where(T >= end[None, :], 1.0, fr)
        fr = np.where(s[None, :] >= dd_d, (T >= dd_d).astype(float), fr)
        act = (fr * pa[None, :] * wa[None, :]).sum(1) / wa.sum()
        actual = np.where(T[:, 0] <= dd_d, act, np.nan)
        f = np.where(~np.isnan(fi[oka]), np.maximum(fi[oka], dd_d + 1), dd_d + 1)
        ff = np.clip((T - dd_d) / (f - dd_d)[None, :], 0, 1)
        fc = pa[None, :] + (100 - pa[None, :]) * ff
        fc = np.where(pa[None, :] >= 100, 100.0, fc)
        fc = (fc * wa[None, :]).sum(1) / wa.sum()
        fcst = np.where(T[:, 0] >= dd_d, fc, np.nan)
    return base, actual, fcst


def scurve_data(e, data_date, points=140):
    dd = _d(data_date)
    if pd.isna(dd) or e.empty:
        return pd.DataFrame()
    dd_d = (dd - EPOCH).total_seconds() / 86400
    cols = [_days(e[c]) for c in ["baseline_start_dt", "baseline_finish_dt", "start_dt", "finish_dt", "actual_start_dt", "actual_finish_dt"]]
    allv = np.concatenate(cols + [[dd_d]])
    allv = allv[~np.isnan(allv)]
    t = np.unique(np.append(np.linspace(allv.min(), max(allv.max(), dd_d), points), dd_d))
    base, actual, fcst = curves_at(e, data_date, t)
    return pd.DataFrame({"date": EPOCH + pd.to_timedelta(t, unit="D"), "Baseline plan": base, "Actual to date": actual, "Forecast": fcst}), dd


def fig_scurve(e, data_date, title="S-curve: planned, actual and forecast"):
    res = scurve_data(e, data_date)
    if isinstance(res, pd.DataFrame):
        return empty(title, "Needs baseline and start/finish dates")
    d, dd = res
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=d["date"], y=d["Baseline plan"], name="Planned (baseline)", line=dict(color=INDIGO, width=3, dash="dash"),
                             hovertemplate="%{x|%Y-%m-%d}<br>Planned %{y:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=d["date"], y=d["Actual to date"], name="Actual", fill="tozeroy", fillcolor="rgba(15,157,138,.12)",
                             line=dict(color=TEAL, width=4), hovertemplate="%{x|%Y-%m-%d}<br>Actual %{y:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=d["date"], y=d["Forecast"], name="Forecast", line=dict(color=AMBER, width=3, dash="dot"),
                             hovertemplate="%{x|%Y-%m-%d}<br>Forecast %{y:.1f}%<extra></extra>"))
    row = d.loc[(d["date"] - dd).abs().idxmin()]
    for nm, col, val, pos in [("Planned", INDIGO, row["Baseline plan"], "top left"), ("Actual", TEAL, row["Actual to date"], "bottom right")]:
        if pd.notna(val):
            fig.add_trace(go.Scatter(x=[dd], y=[val], mode="markers+text", text=[f"{nm} {val:.1f}%"], textposition=pos,
                                     marker=dict(size=11, color=col, line=dict(color="white", width=1.5)), showlegend=False, hoverinfo="skip"))
    fig.add_shape(type="line", x0=dd, x1=dd, y0=0, y1=1, yref="paper", line=dict(color=GREY, width=1.5, dash="dot"))
    fig.add_annotation(x=dd, y=1, yref="paper", text="Data date", showarrow=False, yanchor="bottom", font=dict(color=GREY))
    fig.update_yaxes(range=[0, 105], ticksuffix="%", title_text="Cumulative progress")
    fig.update_layout(title=dict(text=title, font=dict(size=15)), hovermode="x unified")
    return _style(fig, 400)


# ------------------------------------------------------------------ bars and donuts
def planned_actual_bars(df, cat, title, planned="Planned %", actual="Actual %"):
    if df is None or df.empty:
        return empty(title, "No data for this selection")
    fig = go.Figure()
    fig.add_trace(go.Bar(x=df[cat].astype(str), y=df[actual], name="Actual %", marker_color=TEAL, hovertemplate="%{x}<br>Actual %{y:.1f}%<extra></extra>"))
    fig.add_trace(go.Bar(x=df[cat].astype(str), y=df[planned], name="Planned %", marker_color=INDIGO, hovertemplate="%{x}<br>Planned %{y:.1f}%<extra></extra>"))
    fig.update_layout(title=dict(text=title, font=dict(size=15)), barmode="group")
    fig.update_yaxes(range=[0, 105], ticksuffix="%")
    return _style(fig, 340)


def fig_gauge(actual, planned):
    if actual is None:
        return empty("Actual progress vs plan", "Progress not available")
    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta", value=actual, number=dict(suffix="%", valueformat=".1f"),
        delta=dict(reference=planned if planned is not None else actual, valueformat="+.1f", suffix=" pp vs plan",
                   increasing=dict(color=GREEN), decreasing=dict(color=RED)),
        title=dict(text="Actual progress vs plan", font=dict(size=15)),
        gauge=dict(axis=dict(range=[0, 100], ticksuffix="%"), bar=dict(color=TEAL, thickness=0.35), bgcolor="#EEF2F7", borderwidth=0,
                   threshold=dict(line=dict(color=INDIGO, width=4), thickness=0.85, value=planned if planned is not None else actual))))
    return _style(fig, 280, legend=False)


def donut(counts, title, colors=None):
    counts = {k: v for k, v in counts.items() if v}
    if not counts:
        return empty(title, "No data")
    pal = colors or {}
    fallback = [TEAL, INDIGO, GREY, RED, AMBER]
    cols = [pal.get(k, fallback[i % len(fallback)]) for i, k in enumerate(counts)]
    fig = go.Figure(go.Pie(labels=list(counts), values=list(counts.values()), hole=.62, marker=dict(colors=cols), textinfo="percent", sort=False))
    fig.update_layout(title=dict(text=title, font=dict(size=15)),
                      annotations=[dict(text=f"{sum(counts.values())}", showarrow=False, font=dict(size=22, color=NAVY))])
    return _style(fig, 300)


def fig_status(e):
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0)
    late = e["is_late"].fillna(False).astype(bool) if "is_late" in e else pd.Series(False, index=e.index)
    done = pct >= 100
    cats = {"Completed": int(done.sum()), "In progress": int(((pct > 0) & ~done & ~late).sum()),
            "Not started": int(((pct == 0) & ~late).sum()), "Late (finish date passed)": int((late & ~done).sum())}
    return donut(cats, "Activity status", {"Completed": GREEN, "In progress": TEAL, "Not started": GREY, "Late (finish date passed)": RED})


def fig_late(e, data_date, top=10):
    dd = _d(data_date)
    if pd.isna(dd) or "is_late" not in e:
        return empty("Most overdue activities", "No data")
    x = e[e["is_late"].fillna(False).astype(bool)].copy()
    if x.empty:
        return empty("Most overdue activities", "No overdue activities at the data date")
    x["days_late"] = (dd - x["finish_dt"]).dt.days
    x = x.sort_values("days_late", ascending=False).head(top).iloc[::-1]
    fig = go.Figure(go.Bar(x=x["days_late"], y=x["activity_name"].astype(str).str.slice(0, 36), orientation="h", marker=dict(color=RED),
                           text=x["days_late"].astype(int).astype(str) + " d", textposition="outside",
                           hovertemplate="%{y}<br>%{x} days past finish date<extra></extra>"))
    fig.update_layout(title=dict(text=f"Most overdue activities (top {len(x)})", font=dict(size=15)))
    fig.update_xaxes(title_text="Days past finish date")
    return _style(fig, 340, legend=False)


def fig_workload(e):
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0)
    r = e[(pct < 100) & e["finish_dt"].notna()]
    if r.empty:
        return empty("Open activities finishing per month", "No open activities")
    m = r["finish_dt"].dt.to_period("M").value_counts().sort_index()
    fig = go.Figure(go.Bar(x=[p.strftime("%b %Y") for p in m.index], y=m.values, marker=dict(color=AMBER), text=m.values, textposition="outside"))
    fig.update_layout(title=dict(text="Open activities finishing per month", font=dict(size=15)))
    return _style(fig, 320, legend=False)


def fig_monthly(mt):
    if mt is None or mt.empty:
        return empty("Monthly progress", "No dates available")
    fig = go.Figure()
    fig.add_trace(go.Bar(x=mt["Month"], y=mt["Planned (month) %"], name="Planned in month", marker_color=INDIGO, opacity=.75))
    fig.add_trace(go.Bar(x=mt["Month"], y=mt["Actual (month) %"], name="Actual in month", marker_color=TEAL))
    fig.add_trace(go.Scatter(x=mt["Month"], y=mt["Planned cumulative %"], name="Planned cumulative", line=dict(color=INDIGO, width=3, dash="dash"), yaxis="y2"))
    fig.add_trace(go.Scatter(x=mt["Month"], y=mt["Actual cumulative %"], name="Actual cumulative", line=dict(color=TEAL, width=3), yaxis="y2"))
    fig.update_layout(title=dict(text="Monthly and cumulative progress", font=dict(size=15)), barmode="group",
                      yaxis=dict(title="% in month", ticksuffix="%"), yaxis2=dict(title="Cumulative %", overlaying="y", side="right", range=[0, 105], ticksuffix="%"))
    return _style(fig, 380)


def fig_hbar(df, label, value, title, color=RED, suffix=""):
    if df is None or df.empty:
        return empty(title, "Nothing to show")
    x = df.iloc[::-1]
    fig = go.Figure(go.Bar(x=x[value], y=x[label].astype(str).str.slice(0, 40), orientation="h", marker_color=color,
                           text=x[value].round(1).astype(str) + suffix, textposition="outside"))
    fig.update_layout(title=dict(text=title, font=dict(size=15)))
    return _style(fig, 340, legend=False)


def fig_float(e):
    fl = pd.to_numeric(e.get("total_float_days"), errors="coerce")
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0)
    x = fl[(pct < 100) & fl.notna()]
    if x.empty:
        return empty("Total float of open activities", "No float data")
    fig = go.Figure(go.Histogram(x=x.clip(-60, 120), nbinsx=30, marker_color=INDIGO))
    fig.add_vline(x=0, line_color=RED, line_dash="dot")
    fig.update_layout(title=dict(text="Total float of open activities (days)", font=dict(size=15)))
    return _style(fig, 320, legend=False)


def fig_resources(rr):
    if rr is None or rr.empty:
        return empty("Resource units", "No resource assignments")
    x = rr.head(15)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=x["Resource"], y=x["Budget Units"], name="Budget units", marker_color=INDIGO))
    fig.add_trace(go.Bar(x=x["Resource"], y=x["Actual Units"], name="Actual units", marker_color=TEAL))
    fig.update_layout(title=dict(text="Budget vs actual units (top 15 by budget)", font=dict(size=15)), barmode="group")
    return _style(fig, 340)


def fig_snapshots(h):
    if h is None or h.empty:
        return empty("Progress across snapshots", "Upload more than one schedule update")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=h["Data date"], y=h["Actual %"], name="Actual %", mode="lines+markers", line=dict(color=TEAL, width=3)))
    fig.add_trace(go.Scatter(x=h["Data date"], y=h["Planned %"], name="Planned %", mode="lines+markers", line=dict(color=INDIGO, width=3)))
    fig.update_yaxes(ticksuffix="%")
    fig.update_layout(title=dict(text="Progress across snapshots", font=dict(size=15)))
    return _style(fig, 300)
