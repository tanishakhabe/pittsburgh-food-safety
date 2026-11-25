"""Q2 - Facility categories. STARTER PAGE: owned by the Q2 team.

Facility groups come from serving/category_groups.csv (review it as a team).
Extend serving/20_q2_facility_types.sql for group x violation-type marts.
"""
import dash
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from dashboard import data, theme
from dashboard.components import page_header, panel
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q2", name="Facility types", title="Facility types · Pittsburgh Food Safety")


def _figure(d):
    d = d.assign(rate=d.routine_violations / d.routine_inspections).sort_values("rate")
    fig = go.Figure(go.Bar(
        y=d.category_group, x=d.rate, orientation="h", marker=dict(color=theme.SERIES[0]),
        customdata=d[["routine_inspections", "facilities"]],
        hovertemplate=("%{y}<br>%{x:.2f} violations per routine inspection<br>"
                       "%{customdata[0]:,} routine inspections · %{customdata[1]:,} facilities<extra></extra>"),
    ))
    fig.update_layout(height=480, xaxis_title="Violations per routine inspection", yaxis_showgrid=False)
    return fig


def layout(**_):
    return html.Div([
        page_header("Research question 2", "Violations by facility type",
                    "How violation rates differ across facility categories. A facility-type by violation-type "
                    "breakdown is still to come.", badge="In progress"),
        panel("Violations per routine inspection, by facility group",
              "Groups are defined in serving/category_groups.csv. The source has no separate café category.",
              dcc.Graph(id="q2-groups", config=theme.GRAPH_CONFIG)),
    ])


# Figures are built in a callback (not in layout) so they follow the light/dark theme.
@callback(Output("q2-groups", "figure"), Input("theme", "data"))
def _render(dark):
    try:
        fig = _figure(data.q2_group_summary())
    except DataUnavailable as e:
        fig = go.Figure(layout=dict(title=str(e)))
    return theme.themed(fig, dark)
