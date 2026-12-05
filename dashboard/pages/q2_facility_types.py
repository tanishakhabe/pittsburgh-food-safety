"""Q2 - Facility categories."""
from __future__ import annotations

import dash
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from dashboard import data, theme
from dashboard.components import fmt_int, page_header, panel, stat
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q2", name="Facility types", title="Facility types · Pittsburgh Food Safety")


def _rate_figure(d: pd.DataFrame) -> go.Figure:
    d = d.loc[d.routine_inspections > 0].copy().sort_values("rate")
    if d.empty:
        return go.Figure(layout=dict(title="No routine-inspection data available"))

    d["display_group"] = [
        f"{group} †" if not eligible else group
        for group, eligible in zip(d.category_group, d.rank_eligible)
    ]
    d["rank_note"] = d.rank_eligible.map({
        True: f"Included in rankings (at least {data.Q2_MIN_ROUTINE_INSPECTIONS} routine inspections)",
        False: f"Below ranking minimum ({data.Q2_MIN_ROUTINE_INSPECTIONS} routine inspections)",
    })
    customdata = d[["routine_inspections", "routine_facilities", "rank_note"]].to_numpy()
    colors = [theme.SERIES[0] if eligible else theme.NO_DATA for eligible in d.rank_eligible]

    fig = go.Figure(go.Bar(
        y=d.display_group,
        x=d.rate,
        orientation="h",
        marker=dict(color=colors),
        customdata=customdata,
        hovertemplate=(
            "%{y}<br>%{x:.2f} violations per routine inspection<br>"
            "%{customdata[0]:,} routine inspections · %{customdata[1]:,} routine-inspected facilities"
            "<br>%{customdata[2]}<extra></extra>"
        ),
    ))
    fig.update_layout(
        height=max(420, len(d) * 34),
        xaxis_title="Violations per routine inspection",
        yaxis_title=None,
        yaxis_showgrid=False,
    )
    return fig


def _category_mix_figure(d: pd.DataFrame) -> go.Figure:
    if d.empty:
        return go.Figure(layout=dict(title="No routine violation-category data available"))

    top_categories = (
        d.groupby("violation_category").violation_count.sum()
        .sort_values(ascending=False)
        .head(len(theme.SERIES) - 1)
        .index.tolist()
    )
    shown = d.loc[d.violation_category.isin(top_categories)].copy()
    other = (
        d.loc[~d.violation_category.isin(top_categories)]
        .groupby("category_group", as_index=False)
        .agg(
            violation_count=("violation_count", "sum"),
            group_violation_total=("group_violation_total", "first"),
        )
    )
    if not other.empty:
        other["violation_category"] = "Other"
        other["group_share"] = other.violation_count / other.group_violation_total
        shown = pd.concat([shown, other], ignore_index=True)

    categories = top_categories + (["Other"] if not other.empty else [])
    groups = sorted(d.category_group.unique())
    fig = go.Figure()
    for i, category in enumerate(categories):
        subset = shown.loc[shown.violation_category == category]
        fig.add_trace(go.Bar(
            name=category,
            x=subset.category_group,
            y=subset.group_share,
            marker_color=theme.NO_DATA if category == "Other" else theme.SERIES[i],
            customdata=subset.violation_count,
            hovertemplate=(
                "%{x}<br>%{fullData.name}: %{y:.1%}"
                "<br>%{customdata:,} routine citations<extra></extra>"
            ),
        ))

    fig.update_layout(
        barmode="stack",
        height=560,
        xaxis_title="Facility group",
        yaxis=dict(title="Share of routine citations", tickformat=".0%", range=[0, 1]),
        xaxis=dict(categoryorder="array", categoryarray=groups),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def _severity_mix_figure(d: pd.DataFrame) -> go.Figure:
    if d.empty:
        return go.Figure(layout=dict(title="No routine severity data available"))

    d = d.assign(severity=d.severity.fillna("unknown")).groupby(
        ["category_group", "severity"], as_index=False
    ).agg(citation_count=("citation_count", "sum"), severity_share=("severity_share", "sum"))
    groups = sorted(d.category_group.unique())
    fig = go.Figure()
    for severity in ("low", "medium", "high", "unknown"):
        subset = d.loc[d.severity == severity]
        fig.add_trace(go.Bar(
            name=severity.title(),
            x=subset.category_group,
            y=subset.severity_share,
            marker_color=theme.SEVERITY_COLORS[severity],
            customdata=subset.citation_count,
            hovertemplate=(
                "%{x}<br>%{fullData.name}: %{y:.1%}"
                "<br>%{customdata:,} routine citations<extra></extra>"
            ),
        ))

    fig.update_layout(
        barmode="stack",
        height=480,
        xaxis_title="Facility group",
        yaxis=dict(title="Share of routine citations", tickformat=".0%", range=[0, 1]),
        xaxis=dict(categoryorder="array", categoryarray=groups),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def _rate_extremes(ranked: pd.DataFrame) -> list:
    if ranked.empty:
        note = f"No group has at least {data.Q2_MIN_ROUTINE_INSPECTIONS} routine inspections."
        return [
            stat("Highest eligible rate", "Not available", note),
            stat("Lowest eligible rate", "Not available", note),
        ]

    def card(label: str, row: pd.Series):
        note = (
            f"{row.rate:.2f} per routine inspection · "
            f"{fmt_int(row.routine_inspections)} inspections · "
            f"{fmt_int(row.routine_facilities)} facilities"
        )
        return stat(label, row.category_group, note)

    return [card("Highest eligible rate", ranked.iloc[-1]), card("Lowest eligible rate", ranked.iloc[0])]


def layout(**_):
    return html.Div([
        page_header(
            "Research question 2",
            "Violations by facility type",
            "Compare routine violation rates and the mix of violation types and severity across facility groups.",
            badge="Updated",
        ),
        html.Div(id="q2-rate-extremes", className="card stat-strip"),
        panel(
            "Violations per routine inspection",
            f"† Groups below {data.Q2_MIN_ROUTINE_INSPECTIONS} routine inspections are shown for context "
            "but excluded from highest/lowest rankings.",
            dcc.Graph(id="q2-groups", config=theme.GRAPH_CONFIG),
        ),
        panel(
            "Violation-type distribution by facility group",
            "Each bar sums to 100%. Showing the seven most frequent violation types overall plus Other; "
            "hover for routine citation counts.",
            dcc.Graph(id="q2-category-mix", config=theme.GRAPH_CONFIG),
        ),
        panel(
            "Severity distribution by facility group",
            "Each bar sums to 100% of routine citations; Unknown is shown separately.",
            dcc.Graph(id="q2-severity-mix", config=theme.GRAPH_CONFIG),
        ),
        html.P(
            "Facility groups are defined in serving/category_groups.csv. "
            "The source has no separate café category.",
            className="data-note",
        ),
    ])


@callback(
    Output("q2-groups", "figure"),
    Output("q2-rate-extremes", "children"),
    Input("theme", "data"),
)
def _render_rates(dark):
    try:
        fig = _rate_figure(data.q2_group_rates())
        ranked = data.q2_ranked_group_rates()
        extremes = _rate_extremes(ranked)
    except DataUnavailable as e:
        fig = go.Figure(layout=dict(title=str(e)))
        extremes = html.Div(str(e), className="empty")
    return theme.themed(fig, dark), extremes


@callback(Output("q2-category-mix", "figure"), Input("theme", "data"))
def _render_category_mix(dark):
    try:
        fig = _category_mix_figure(data.q2_group_category())
    except DataUnavailable as e:
        fig = go.Figure(layout=dict(title=str(e)))
    return theme.themed(fig, dark)


@callback(Output("q2-severity-mix", "figure"), Input("theme", "data"))
def _render_severity_mix(dark):
    try:
        fig = _severity_mix_figure(data.q2_group_severity())
    except DataUnavailable as e:
        fig = go.Figure(layout=dict(title=str(e)))
    return theme.themed(fig, dark)
