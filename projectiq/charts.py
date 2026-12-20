"""Charts for ProjectIQ: where we planned to be, where we are, where we are going."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go

CYAN, PURPLE, AMBER, GREEN, RED, GREY = "#35C7F3", "#8B7CFF", "#F4B860", "#28C997", "#F16C83", "#6F829B"
TEXT = "#D3E0F0"


def _style(fig, height=380, legend=True):
    fig.update_layout(
        template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=TEXT, size=13), height=height, margin=dict(t=40, b=10, l=10, r=10),
        legend=dict(orientation="h", yanchor="top", y=-0.12, x=0, title_text="") if legend else None,
        showlegend=legend,
    )
    fig.update_xaxes(gridcolor="rgba(137,177,220,.12)", zeroline=False)
    fig.update_yaxes(gridcolor="rgba(137,177,220,.12)", zeroline=False)
    return fig


def _d(s):
    return pd.to_datetime(s, errors="coerce")


def _frac(t, a, b):
    """Share (0..1) of the way from a to b at each time t. t: (T,1) days, a,b: (1,N) days."""
    span = np.where((b - a) <= 0, 1.0, b - a)
    f = np.clip((t - a) / span, 0, 1)
    return np.where(t >= b, 1.0, f)


def scurve_data(e, data_date, points=140):
    """Cumulative progress (weighted, %) over time: baseline plan, actual to date, forecast."""
    dd = _d(data_date)
    if pd.isna(dd) or e.empty:
        return pd.DataFrame()
    w_all = pd.to_numeric(e.get("weight", 1.0), errors="coerce").fillna(0).to_numpy(float)
    epoch = pd.Timestamp("1970-01-01")
    days = lambda s: ((_d(s) - epoch).dt.total_seconds() / 86400).to_numpy(float)
    dd_d = (dd - epoch).total_seconds() / 86400

    bs, bf = days(e["baseline_start_dt"]), days(e["baseline_finish_dt"])
    st_, fi = days(e["start_dt"]), days(e["finish_dt"])
    as_, af = days(e["actual_start_dt"]), days(e["actual_finish_dt"])
    p = pd.to_numeric(e["actual_pct"], errors="coerce").to_numpy(float)

    all_dates = np.concatenate([bs, bf, st_, fi, as_, af, [dd_d]])
    all_dates = all_dates[~np.isnan(all_dates)]
    t0, t1 = all_dates.min(), max(all_dates.max(), dd_d)
    t = np.linspace(t0, t1, points)
    t = np.unique(np.append(t, dd_d))  # the data date is always a point
    T = t[:, None]

    # baseline plan (same rows and weights as the "planned progress" box)
    okb = ~np.isnan(bs) & ~np.isnan(bf) & (bf >= bs) & (w_all > 0)
    base = np.full(len(t), np.nan)
    if okb.any():
        fr = _frac(T, bs[okb][None, :], bf[okb][None, :])
        base = (fr * w_all[okb][None, :]).sum(1) / w_all[okb].sum() * 100

    # actual to date and forecast (same rows and weights as the "actual progress" box)
    oka = ~np.isnan(p) & (w_all > 0)
    actual = np.full(len(t), np.nan)
    fcst = np.full(len(t), np.nan)
    if oka.any():
        pa, wa = p[oka], w_all[oka]
        s = np.where(~np.isnan(as_[oka]), as_[oka], np.where(~np.isnan(st_[oka]), st_[oka], dd_d))
        end = np.where((pa >= 100) & ~np.isnan(af[oka]), af[oka], dd_d)
        end = np.maximum(end, s + 1e-6)
        fr_a = np.clip((T - s[None, :]) / (end - s)[None, :], 0, 1)
        fr_a = np.where(T >= end[None, :], 1.0, fr_a)
        fr_a = np.where(s[None, :] >= dd_d, (T >= dd_d).astype(float), fr_a)  # started on/after data date: counts at the data date
        act = (fr_a * pa[None, :] * wa[None, :]).sum(1) / wa.sum()
        actual = np.where(t <= dd_d, act, np.nan)

        f = np.where(~np.isnan(fi[oka]), np.maximum(fi[oka], dd_d + 1), dd_d + 1)
        fr_f = np.clip((T - dd_d) / (f - dd_d)[None, :], 0, 1)
        fc = pa[None, :] + (100 - pa[None, :]) * fr_f
        fc = np.where(pa[None, :] >= 100, 100.0, fc)
        fc = (fc * wa[None, :]).sum(1) / wa.sum()
        fcst = np.where(t >= dd_d, fc, np.nan)

    return pd.DataFrame({"date": epoch + pd.to_timedelta(t, unit="D"), "Baseline plan": base,
                         "Actual to date": actual, "Forecast": fcst}), dd


def fig_scurve(e, data_date):
    res = scurve_data(e, data_date)
    if isinstance(res, pd.DataFrame) or res is None:
        return None
    d, dd = res
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=d["date"], y=d["Baseline plan"], name="Baseline plan (where we planned to be)",
                             line=dict(color=PURPLE, width=3, dash="dash"), hovertemplate="%{x|%Y-%m-%d}<br>Baseline %{y:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=d["date"], y=d["Actual to date"], name="Actual (where we are)", fill="tozeroy",
                             fillcolor="rgba(53,199,243,.14)", line=dict(color=CYAN, width=4), hovertemplate="%{x|%Y-%m-%d}<br>Actual %{y:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=d["date"], y=d["Forecast"], name="Forecast (where we are going)",
                             line=dict(color=AMBER, width=3, dash="dot"), hovertemplate="%{x|%Y-%m-%d}<br>Forecast %{y:.1f}%<extra></extra>"))
    row = d.loc[(d["date"] - dd).abs().idxmin()]
    for name, col, val, pos in [("Planned", PURPLE, row["Baseline plan"], "top left"), ("Actual", CYAN, row["Actual to date"], "bottom right")]:
        if pd.notna(val):
            fig.add_trace(go.Scatter(x=[dd], y=[val], mode="markers+text", text=[f"{name} {val:.1f}%"], textposition=pos,
                                     marker=dict(size=11, color=col, line=dict(color="white", width=1.5)), showlegend=False, hoverinfo="skip"))
    fig.add_shape(type="line", x0=dd, x1=dd, y0=0, y1=1, yref="paper", line=dict(color=GREY, width=1.5, dash="dot"))
    fig.add_annotation(x=dd, y=1, yref="paper", text="Data date", showarrow=False, yanchor="bottom", font=dict(color=GREY))
    fig.update_yaxes(range=[0, 105], ticksuffix="%", title_text="Cumulative progress")
    fig.update_layout(title=dict(text="S-curve: where we planned to be, where we are, where we are going", font=dict(size=16)), hovermode="x unified")
    return _style(fig, 430)


def fig_gauge(actual, planned):
    if actual is None:
        return None
    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta", value=actual,
        number=dict(suffix="%", valueformat=".1f"),
        delta=dict(reference=planned if planned is not None else actual, valueformat="+.1f", suffix=" pp vs plan",
                   increasing=dict(color=GREEN), decreasing=dict(color=RED)),
        title=dict(text="Actual progress vs plan", font=dict(size=15)),
        gauge=dict(axis=dict(range=[0, 100], ticksuffix="%"), bar=dict(color=CYAN, thickness=0.35),
                   bgcolor="rgba(137,177,220,.10)", borderwidth=0,
                   threshold=dict(line=dict(color=PURPLE, width=4), thickness=0.85, value=planned if planned is not None else actual))))
    return _style(fig, 300, legend=False)


def fig_status(e):
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0)
    late = e["is_late"].fillna(False).astype(bool) if "is_late" in e else pd.Series(False, index=e.index)
    done = pct >= 100
    cats = {"Completed": int(done.sum()), "In progress": int(((pct > 0) & ~done & ~late).sum()),
            "Not started": int(((pct == 0) & ~late).sum()), "Late (finish date passed)": int((late & ~done).sum())}
    cats = {k: v for k, v in cats.items() if v}
    if not cats:
        return None
    colors = {"Completed": GREEN, "In progress": CYAN, "Not started": GREY, "Late (finish date passed)": RED}
    fig = go.Figure(go.Pie(labels=list(cats), values=list(cats.values()), hole=.66, marker=dict(colors=[colors[k] for k in cats]),
                           textinfo="value", sort=False))
    fig.update_layout(title=dict(text="Activity status", font=dict(size=15)),
                      annotations=[dict(text=f"{sum(cats.values())}<br>activities", showarrow=False, font=dict(size=15, color=TEXT))])
    return _style(fig, 300)


def fig_late(e, data_date, top=10):
    dd = _d(data_date)
    if pd.isna(dd) or "is_late" not in e:
        return None
    x = e[e["is_late"].fillna(False).astype(bool)].copy()
    if x.empty:
        return None
    x["days_late"] = (dd - x["finish_dt"]).dt.days
    x = x.sort_values("days_late", ascending=False).head(top).iloc[::-1]
    label = x["activity_name"].astype(str).str.slice(0, 38)
    fig = go.Figure(go.Bar(x=x["days_late"], y=label, orientation="h", marker=dict(color=RED),
                           text=x["days_late"].astype(int).astype(str) + " d", textposition="outside",
                           customdata=x["activity_id"], hovertemplate="%{y}<br>%{x} days past finish date<extra></extra>"))
    fig.update_layout(title=dict(text=f"Most overdue activities (top {len(x)})", font=dict(size=15)))
    fig.update_xaxes(title_text="Days past finish date")
    return _style(fig, 340, legend=False)


def fig_workload(e):
    pct = pd.to_numeric(e["actual_pct"], errors="coerce").fillna(0)
    r = e[(pct < 100) & e["finish_dt"].notna()]
    if r.empty:
        return None
    m = r["finish_dt"].dt.to_period("M").value_counts().sort_index()
    fig = go.Figure(go.Bar(x=[p.strftime("%b %Y") for p in m.index], y=m.values, marker=dict(color=AMBER),
                           text=m.values, textposition="outside"))
    fig.update_layout(title=dict(text="Where we are going: open activities finishing per month", font=dict(size=15)))
    fig.update_yaxes(title_text="Activities")
    return _style(fig, 340, legend=False)
