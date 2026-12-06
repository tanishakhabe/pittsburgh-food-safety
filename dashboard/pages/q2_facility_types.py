"""Q2 - Facility types."""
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
        True: "Included in rankings",
        False: "Not ranked: insufficient routine inspections",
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
        xaxis_title="Facility type",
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
        xaxis_title="Facility type",
        yaxis=dict(title="Share of routine citations", tickformat=".0%", range=[0, 1]),
        xaxis=dict(categoryorder="array", categoryarray=groups),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def _rate_extremes(ranked: pd.DataFrame) -> list:
    if ranked.empty:
        note = "No facility type has enough routine inspections to be ranked."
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


def _subq(code: str, question: str, answer: str) -> html.Div:
    return html.Div(className="subq", children=[
        html.Div(code, className="eyebrow"),
        html.H2(question, className="subq-title"),
        html.P(answer, className="subq-answer"),
    ])


def layout(**_):
    return html.Div([
        page_header(
            "Research question 2",
            "Violations by facility type",
            "Compare routine violation rates and the mix of violation types and severity across facility types.",
        ),
        _subq(
            "Q2a · Average routine rate",
            "What is the average number of violations per routine inspection for each facility type?",
            "Restaurants with liquor have about 5.61 violations per routine inspection. Mobile and temporary facilities have about 1.48 violations per routine inspection. ",
        ),
        panel(
            "Violations per routine inspection",
            "Facility types without enough routine inspections are still shown for context "
            "but excluded from highest/lowest rankings.",
            dcc.Graph(id="q2-groups", config=theme.GRAPH_CONFIG),
        ),
        _subq(
            "Q2b · Highest and lowest rates",
            "Which facility type has the highest average number of violations per routine inspection? "
            "Which has the lowest?",
            "The highest average violations rate is about 3.8 times the lowest violations rate.",
        ),
        html.Div(id="q2-rate-extremes", className="card stat-strip"),
        _subq(
            "Q2c · Violation Type distribution",
            "What is the distribution of violation types per routine inspection for each facility type?",
            "The top seven violation types account for only about half of routine citations in most facility types.",
        ),
        panel(
            "Violation type distribution by facility type",
            "Each bar sums to 100%. Showing the seven most frequent violation types overall plus Other; "
            "hover for routine citation counts.",
            dcc.Graph(id="q2-category-mix", config=theme.GRAPH_CONFIG),
        ),
        _subq(
            "Q2d · Violation Severity distribution",
            "What is the distribution of the severity of violations per routine inspection for each facility "
            "type?",
            "Mobile and temporary facilities have a visibly larger share of medium and high severity violations than other facility types.",
        ),
        panel(
            "Severity distribution by facility type",
            "Each bar sums to 100% of routine citations; Unknown is shown separately.",
            dcc.Graph(id="q2-severity-mix", config=theme.GRAPH_CONFIG),
        ),
        html.P(
            "Facility types are defined in serving/category_groups.csv. "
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
