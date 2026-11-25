"""Q2 - Facility categories. STARTER PAGE: owned by the Q2 team.

Facility groups come from serving/category_groups.csv (review it as a team).
Extend serving/20_q2_facility_types.sql for group x violation-type marts.
"""
import dash
import plotly.graph_objects as go
from dash import dcc, html

from dashboard import data, theme
from dashboard.components import section
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q2", name="Q2 · Facility types",
                   title="Q2 · Facility types · Pittsburgh Food Safety")


def layout(**_):
    try:
        d = data.q2_group_summary()
    except DataUnavailable as e:
        return html.Div(str(e), className="card empty")

    d = d.assign(rate=d.routine_violations / d.routine_inspections).sort_values("rate")
    fig = go.Figure(go.Bar(
        y=d.category_group, x=d.rate, orientation="h", marker=dict(color=theme.SERIES[0]),
        customdata=d[["routine_inspections", "facilities"]],
        hovertemplate=("%{y}<br>%{x:.2f} violations per routine inspection<br>"
                       "%{customdata[0]:,} routine inspections · %{customdata[1]:,} facilities<extra></extra>"),
    ))
    fig.update_layout(height=480, xaxis_title="Violations per routine inspection", yaxis_showgrid=False)

    return html.Div([
        html.H1("How do violations differ across facility types?", className="page-title"),
        html.P("Starter page for the Q2 team. A group × violation-type heatmap and drilldowns are still to come. "
               "The source has no separate café category; groups are defined in serving/category_groups.csv.",
               className="page-lede"),
        html.Div(className="card", children=[
            section("Average violations per routine inspection, by facility group"),
            dcc.Graph(figure=fig, config=theme.GRAPH_CONFIG)]),
    ])
