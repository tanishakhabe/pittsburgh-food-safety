"""Q1 - Common and recurring violations, and their association with permit status and nonprofit status.

One section per sub-question. Each opens with a plain-language answer computed from the data, followed by
the charts that support it. Rates are violations per routine inspection, county-wide, 2014 to July 2025.
"""
from __future__ import annotations

import dash
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from dashboard import data, theme
from dashboard.components import fmt_int, page_header, panel, stat, stat_strip
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q1", name="Violations", title="Violations · Pittsburgh Food Safety")

TOP_N = 15
GRAPHS = ["q1-common", "q1-recur", "q1-repeat-fac", "q1-placard", "q1-before", "q1-status", "q1-np-groups",
          "q1-np-adjust"]
FORPROFIT, NONPROFIT = theme.SERIES[0], theme.SERIES[1]
RATE_AXIS = "Violations per routine inspection"
HISTORY_LABELS = {"Never": "Never given one", "Consumer Alert": "Later given a Consumer Alert",
                  "Closure": "Later ordered closed"}


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
def _ratio(c: dict) -> str:
    return f"{c['rr']:.2f}× (95% CI {c['lo']:.2f} to {c['hi']:.2f})"


def _subq(code: str, question: str, answer) -> html.Div:
    return html.Div(className="subq", children=[
        html.Div(code, className="eyebrow"),
        html.H2(question, className="subq-title"),
        html.P(answer, className="subq-answer"),
    ])


def _graph(id_: str, height: int) -> dcc.Graph:
    return dcc.Graph(id=id_, config=theme.GRAPH_CONFIG, style={"height": f"{height}px"})


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------
def _top(cs: pd.DataFrame) -> pd.DataFrame:
    return cs.nlargest(TOP_N, "violations")


def _common_figure(cs: pd.DataFrame) -> go.Figure:
    top = _top(cs).sort_values("violations")
    prevalence = 100 * top.routine_inspections_cited / top.routine_inspections
    fig = go.Figure()
    for sev in theme.SEVERITIES:
        fig.add_trace(go.Bar(
            y=top.violation_category, x=top[f"v_{sev}"], orientation="h", name=sev.title(),
            marker=dict(color=theme.SEVERITY_COLORS[sev], line=dict(color=theme.SURFACE, width=1)),
            customdata=np.c_[top.violations, prevalence],
            hovertemplate=("%{y}<br>" + sev.title() + ": %{x:,} of %{customdata[0]:,} citations"
                           "<br>Cited at %{customdata[1]:.0f}% of routine inspections<extra></extra>")))
    fig.add_trace(go.Scatter(
        x=top.violations, y=top.violation_category, mode="text", text=[f"  {p:.0f}%" for p in prevalence],
        textposition="middle right", textfont=dict(color=theme.INK_2, size=11), showlegend=False,
        hoverinfo="skip", cliponaxis=False))
    fig.update_layout(barmode="stack", xaxis=dict(title="Citations (all inspections)",
                                                  range=[0, top.violations.max() * 1.1]),
                      yaxis_showgrid=False, legend_traceorder="normal")
    return fig


def _recur_figure(cs: pd.DataFrame, rec: pd.DataFrame) -> go.Figure:
    d = rec[rec.violation_category.isin(_top(cs).violation_category)].sort_values("lift")
    xs, ys = [], []
    for row in d.itertuples():
        xs += [100 * row.base, 100 * row.recur, None]
        ys += [row.violation_category, row.violation_category, None]
    fig = go.Figure([
        go.Scatter(x=xs, y=ys, mode="lines", line=dict(color=theme.AXIS, width=2), hoverinfo="skip",
                   showlegend=False),
        go.Scatter(x=100 * d.base, y=d.violation_category, mode="markers", name="At any routine inspection",
                   marker=dict(color=theme.WITHIN, size=9),
                   hovertemplate="%{y}<br>Cited at %{x:.0f}% of routine inspections<extra></extra>"),
        go.Scatter(x=100 * d.recur, y=d.violation_category, mode="markers+text",
                   name="At the next one, after being cited", marker=dict(color=theme.SERIES[0], size=10),
                   text=[f"{v:.1f}×" for v in d.lift], textposition="middle right",
                   textfont=dict(color=theme.INK_2, size=11), cliponaxis=False,
                   customdata=np.c_[d.cited_again_next, d.cited_with_next, d.lift],
                   hovertemplate=("%{y}<br>Cited again at %{x:.0f}% of next routine inspections "
                                  "(%{customdata[0]:,} of %{customdata[1]:,})"
                                  "<br>%{customdata[2]:.1f}× its usual rate<extra></extra>")),
    ])
    fig.update_layout(xaxis=dict(title="Share of routine inspections citing the type", ticksuffix="%",
                                 range=[0, 100 * d.recur.max() + 10]),
                      yaxis_showgrid=False, legend_traceorder="normal")
    return fig


def _repeat_facility_figure(cs: pd.DataFrame) -> go.Figure:
    d = cs.nlargest(TOP_N, "facilities_cited_2plus").sort_values("facilities_cited_2plus")
    share = 100 * d.facilities_cited_2plus / d.facilities_cited
    fig = go.Figure(go.Bar(
        y=d.violation_category, x=d.facilities_cited_2plus, orientation="h", marker_color=theme.SERIES[0],
        text=[f"{s:.0f}%" for s in share], textposition="outside", textfont=dict(color=theme.INK_2, size=11),
        cliponaxis=False, customdata=np.c_[d.facilities_cited, share],
        hovertemplate=("%{y}<br>%{x:,} facilities cited for it at two or more inspections"
                       "<br>%{customdata[1]:.0f}% of the %{customdata[0]:,} facilities ever cited for it"
                       "<extra></extra>")))
    fig.update_layout(xaxis=dict(title="Facilities cited at two or more inspections",
                                 range=[0, d.facilities_cited_2plus.max() * 1.12]), yaxis_showgrid=False)
    return fig


def _rate_bars(d: pd.DataFrame, labels: list[str], colors: list[str], ref: float | None = None) -> go.Figure:
    """Horizontal rate bars with facility-clustered 95% CIs; rows without enough facilities are grey."""
    hover = []
    for lab, r in zip(labels, d.itertuples()):
        ci = (f"95% CI {r.lo:.2f} to {r.hi:.2f}" if r.sufficient
              else f"Fewer than {data.Q1_MIN_FACILITIES} facilities: no interval")
        hover.append(f"{lab}<br>{r.rate:.2f} violations per routine inspection<br>{ci}"
                     f"<br>{r.inspections:,} routine inspections · {r.facilities:,} facilities")
    ticks = [f"{lab}<br><span style='font-size:10px'>{r.inspections:,} inspections</span>"
             for lab, r in zip(labels, d.itertuples())]
    fig = go.Figure(go.Bar(
        y=ticks, x=d.rate, orientation="h",
        marker_color=[c if s else theme.NO_DATA for c, s in zip(colors, d.sufficient)],
        error_x=dict(type="data", symmetric=False, array=(d.hi - d.rate).to_numpy(),
                     arrayminus=(d.rate - d.lo).to_numpy(), color=theme.INK_2, thickness=1.2, width=4),
        hovertext=hover, hoverinfo="text"))
    if ref is not None:
        fig.add_vline(x=ref, line=dict(color=theme.MUTED, dash="dot", width=1))
    fig.update_layout(xaxis_title=RATE_AXIS, yaxis=dict(showgrid=False, autorange="reversed"), bargap=0.35)
    return fig


def _placard_figure(p: pd.DataFrame) -> go.Figure:
    p = p[p.placard_code > 0]
    colors = [theme.SERIES[0] if c == 1 else theme.ABOVE for c in p.placard_code]
    return _rate_bars(p, p.placard.tolist(), colors)


def _before_figure(rates: pd.DataFrame) -> go.Figure:
    d = rates.set_index("history").reindex(list(HISTORY_LABELS)).dropna(subset=["rate"]).reset_index()
    colors = [theme.SERIES[0] if h == "Never" else theme.ABOVE for h in d.history]
    return _rate_bars(d, [HISTORY_LABELS[h] for h in d.history], colors)


def _status_figure(rates: pd.DataFrame) -> go.Figure:
    order = {1: 0, 7: 1}
    d = rates.assign(o=rates.status_code.map(order).fillna(2 + rates.status_code)).sort_values("o")
    colors = [theme.SERIES[0] if c in order else theme.WITHIN for c in d.status_code]
    return _rate_bars(d, d.status.tolist(), colors)


def _nonprofit_groups_figure(by_group: pd.DataFrame) -> go.Figure:
    both = by_group.groupby("category_group").owner.nunique()
    d = by_group[by_group.category_group.isin(both[both == 2].index)]
    order = (d[d.owner == "For-profit"].sort_values("rate").category_group.tolist())
    fig = go.Figure()
    for owner, color in (("For-profit", FORPROFIT), ("Nonprofit", NONPROFIT)):
        s = d[d.owner == owner].set_index("category_group").reindex(order)
        hover = [f"{g} · {owner}<br>{r.rate:.2f} violations per routine inspection<br>"
                 + (f"95% CI {r.lo:.2f} to {r.hi:.2f}" if r.sufficient
                    else f"Fewer than {data.Q1_MIN_FACILITIES} facilities: no interval")
                 + f"<br>{r.inspections:,} routine inspections · {r.facilities:,} facilities"
                 for g, r in zip(order, s.itertuples())]
        fig.add_trace(go.Scatter(
            x=s.rate, y=order, mode="markers", name=owner, offsetgroup=owner,
            marker=dict(color=color, size=10, symbol=["circle" if ok else "circle-open" for ok in s.sufficient],
                        line=dict(color=color, width=2)),
            error_x=dict(type="data", symmetric=False, array=(s.hi - s.rate).to_numpy(),
                         arrayminus=(s.rate - s.lo).to_numpy(), color=color, thickness=1.5, width=0),
            hovertext=hover, hoverinfo="text"))
    fig.update_layout(scattermode="group", scattergap=0.55, xaxis=dict(title=RATE_AXIS, rangemode="tozero"),
                      yaxis_showgrid=False, legend_traceorder="normal")
    return fig


def _nonprofit_adjust_figure(overall: pd.DataFrame, by_group_cmp: dict, cmp: dict) -> go.Figure:
    o = overall.set_index("owner")
    crude = o.rate["Nonprofit"] / o.rate["For-profit"]
    se = np.hypot(o.se["Nonprofit"] / o.rate["Nonprofit"], o.se["For-profit"] / o.rate["For-profit"])
    rows = [("All facilities pooled", crude, crude * np.exp(-data.Z95 * se), crude * np.exp(data.Z95 * se),
             theme.WITHIN),
            ("Same facility group", by_group_cmp["rr"], by_group_cmp["lo"], by_group_cmp["hi"], theme.WITHIN),
            ("Same facility group and year", cmp["rr"], cmp["lo"], cmp["hi"], NONPROFIT)]
    fig = go.Figure()
    for label, rr, lo, hi, color in rows:
        fig.add_trace(go.Scatter(
            x=[rr], y=[label], mode="markers+text", marker=dict(color=color, size=12, symbol="diamond"),
            error_x=dict(type="data", symmetric=False, array=[hi - rr], arrayminus=[rr - lo], color=color,
                         thickness=2, width=6),
            text=[f"{rr:.2f}×"], textposition="top center", textfont=dict(color=theme.INK_2, size=12),
            showlegend=False, hovertext=f"{label}<br>Nonprofit rate is {rr:.2f}× the for-profit rate"
                                        f"<br>95% CI {lo:.2f} to {hi:.2f}", hoverinfo="text"))
    fig.add_vline(x=1, line=dict(color=theme.MUTED, dash="dot", width=1))
    fig.update_layout(xaxis=dict(title="Nonprofit rate ÷ for-profit rate", type="log",
                                 tickvals=[0.4, 0.5, 0.6, 0.8, 1, 1.25], ticktext=["0.4×", "0.5×", "0.6×", "0.8×",
                                                                                 "same", "1.25×"],
                                 range=[np.log10(0.38), np.log10(1.3)]),
                      yaxis=dict(showgrid=False, autorange="reversed"), margin=dict(t=24))
    return fig


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def _answers() -> tuple[list, dict]:
    cs = data.q1_category_summary()
    rec = data.q1_recurrence()
    fy = data.q1_facility_year()
    placard = data.q1_placard_rates().set_index("placard_code")
    enf_rates, enf = data.q1_enforcement()
    st_rates, st = data.q1_status()
    np_overall, _, npc, _ = data.q1_nonprofit()

    total = cs.violations.sum()
    top = cs.iloc[0]
    top5 = cs.violations.head(5).sum() / total
    high = cs.loc[cs.v_high.idxmax()]
    kpis = [
        stat("Violations cited", fmt_int(total), "2014 to July 2025"),
        stat("Violation types", str(len(cs)), "Health Department categories"),
        stat("Per routine inspection", f"{fy.violations.sum() / fy.inspections.sum():.2f}", "violations, county-wide"),
        stat("Repeat citations", f"{cs.repeat_violations.sum() / total:.0%}",
             "same type as the facility's previous inspection"),
        stat("Consumer Alert or closure", fmt_int(fy.loc[fy.first_enforcement.notna(), "facility_id"].nunique()),
             "facilities, at least once"),
    ]

    in_top = rec[rec.violation_category.isin(_top(cs).violation_category)]
    sticky = in_top.loc[in_top.lift.idxmax()]
    spread = cs.loc[cs.facilities_cited_2plus.idxmax()]

    er = enf_rates.set_index("history")
    later = er.drop(index="Never")
    later_rate = later.violations.sum() / later.inspections.sum()
    sr = st_rates.set_index("status_code")
    no = np_overall.set_index("owner")

    a = {
        "common": [html.B(top.violation_category), f" is the most common violation: {int(top.violations):,} "
                   f"citations, found at {top.routine_inspections_cited / top.routine_inspections:.0%} of routine "
                   f"inspections. The five most common types make up {top5:.0%} of all citations. Most are rated "
                   f"low severity; the type with the most high-severity citations is ",
                   html.B(high.violation_category), f" ({int(high.v_high):,})."],
        "recur": ["Every common type is more likely to be cited at a facility's next routine inspection after it "
                  "has been cited than at a typical one, so violations do tend to come back. ",
                  html.B(sticky.violation_category), f" recurs most: cited again at {sticky.recur:.0%} of next "
                  f"inspections, {sticky.lift:.1f}× its usual {sticky.base:.0%}. ",
                  html.B(spread.violation_category), f" is the most widespread repeat problem: "
                  f"{int(spread.facilities_cited_2plus):,} facilities were cited for it at two or more inspections."],
        "permit": [f"Yes. Inspections that end in a Consumer Alert find {placard.rate[2]:.1f} violations on average, "
                   f"and those that end in an order to close {placard.rate[3]:.1f}, against "
                   f"{placard.rate[1]:.1f} for Inspected & Permitted. That is expected, since the placard follows "
                   "from what the inspector finds. The stronger evidence comes earlier: facilities later given a "
                   f"Consumer Alert or closure already averaged {later_rate:.1f} violations per routine inspection "
                   "before it, ", html.B(_ratio(enf)), " the rate of facilities never given one in the same "
                   "facility group and year. Current operational status matters much less: facilities now out of "
                   f"business averaged {sr.rate[7]:.2f} against {sr.rate[1]:.2f} for active ones, ",
                   html.B(_ratio(st)), " after the same adjustment."],
        "nonprofit": [f"Yes, but less than the raw numbers suggest. Nonprofit facilities average "
                      f"{no.rate['Nonprofit']:.2f} violations per routine inspection against "
                      f"{no.rate['For-profit']:.2f} for for-profit ones. Much of that gap comes from what kind of "
                      "facility they are: most nonprofits are schools, childcare and care homes, which have low "
                      "rates whoever runs them. Compared within the same facility group and year, nonprofits "
                      "have ", html.B(_ratio(npc)), " the for-profit rate."],
    }
    return kpis, a


def layout(**_):
    try:
        kpis, a = _answers()
    except DataUnavailable as e:
        return html.Div(str(e), className="card empty")

    return html.Div([
        page_header(
            "Research question 1", "Common and recurring violations",
            "Which violations are most common, which keep coming back at the same facility, and whether "
            "violations are associated with permit status or nonprofit status. County-wide, 2014 to July 2025.",
            aside=dcc.Link(["Methods", html.Span(className="icon icon-arrow")], href="/methods#q1",
                           className="link-arrow")),
        stat_strip(kpis),

        _subq("Q1a · Most common", "Which violations are cited most often?", a["common"]),
        panel("Most common violation types",
              f"Top {TOP_N} by citations, split by severity. The label is the share of routine inspections that "
              "cite the type.", _graph("q1-common", 500)),

        _subq("Q1b · Recurring", "Which violations keep coming back at the same facility?", a["recur"]),
        html.Div(className="grid grid-2", children=[
            panel("Cited again at the next inspection",
                  "Grey: share of routine inspections that cite the type. Blue: share of a facility's next routine "
                  "inspections that cite it again after it was cited. The label is how many times more likely.",
                  _graph("q1-recur", 520)),
            panel("Facilities with repeated citations",
                  "Facilities cited for the type at two or more inspections (any purpose). The label is their "
                  "share of all facilities ever cited for it.", _graph("q1-repeat-fac", 520)),
        ]),

        _subq("Q1c · Permit status", "Are violations associated with permit status?", a["permit"]),
        html.Div(className="grid grid-2", children=[
            panel("Violations by inspection outcome",
                  "The permit decision (placard) given at the end of each routine inspection. Bars show 95% "
                  "intervals; grey rows have too few facilities for one.", _graph("q1-placard", 380)),
            panel("Violations before a Consumer Alert or closure",
                  "Routine inspections before a facility's first Consumer Alert or closure, against all routine "
                  "inspections of facilities never given one.", _graph("q1-before", 380)),
        ]),
        panel("Violations by current facility status",
              "The status recorded for each facility today. WPRDC documents only 1 (active) and 7 (out of "
              "business); the other codes are undocumented and shown in grey.", _graph("q1-status", 330)),

        _subq("Q1d · Nonprofit status", "Are violations associated with nonprofit status?", a["nonprofit"]),
        html.Div(className="grid grid-2", children=[
            panel("Nonprofit and for-profit facilities of the same type",
                  "Facility groups with both kinds. Hollow markers: fewer than "
                  f"{data.Q1_MIN_FACILITIES} facilities, so no interval.", _graph("q1-np-groups", 400)),
            panel("Raw and like-for-like comparison",
                  "Nonprofit rate as a multiple of the for-profit rate, with 95% intervals. Comparing within the "
                  "same facility group, then also the same year, closes much of the raw gap.", _graph("q1-np-adjust", 400)),
        ]),
        html.P(["Nonprofit status is not in the 2014 to 2025 files. It comes from WPRDC's 2025-present inspections "
                "file, matched to these facilities by name, address and opening date, so it covers facilities "
                "still operating in 2025 and assumes their status did not change. ",
                dcc.Link("How each number is computed", href="/methods#q1"), "."], className="data-note"),
    ])


# Figures are built in a callback (not in layout) so they follow the light/dark theme.
@callback(*[Output(g, "figure") for g in GRAPHS], Input("theme", "data"))
def _render(dark):
    try:
        cs = data.q1_category_summary()
        enf_rates, _ = data.q1_enforcement()
        st_rates, _ = data.q1_status()
        np_overall, np_groups, npc, npc_group = data.q1_nonprofit()
        figs = [_common_figure(cs), _recur_figure(cs, data.q1_recurrence()), _repeat_facility_figure(cs),
                _placard_figure(data.q1_placard_rates()), _before_figure(enf_rates), _status_figure(st_rates),
                _nonprofit_groups_figure(np_groups), _nonprofit_adjust_figure(np_overall, npc_group, npc)]
    except DataUnavailable as e:
        figs = [go.Figure(layout=dict(title=str(e))) for _ in GRAPHS]
    return [theme.themed(f, dark) for f in figs]
