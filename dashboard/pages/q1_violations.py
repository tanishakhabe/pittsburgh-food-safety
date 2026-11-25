"""Q1 - Common and recurring violations. STARTER PAGE: owned by the Q1 team.

Pattern to follow: add marts in serving/10_q1_violations.sql, a cached loader in
dashboard/data.py, then figures + callbacks here. Use components.filter_bar("q1")
once the marts have year / purpose / facility-group grain.
"""
import dash
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from dashboard import data, theme
from dashboard.components import section
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q1", name="Q1 · Violations", title="Q1 · Violations · Pittsburgh Food Safety")


def _figures(d):
    top = d.nlargest(15, "violations").iloc[::-1]
    fig = go.Figure()
    for sev in theme.SEVERITIES:
        fig.add_trace(go.Bar(y=top.violation_category, x=top[f"v_{sev}"], orientation="h", name=sev.title(),
                             marker=dict(color=theme.SEVERITY_COLORS[sev], line=dict(color=theme.SURFACE, width=1)),
                             hovertemplate=f"%{{y}}<br>{sev.title()}: %{{x:,}}<extra></extra>"))
    fig.update_layout(barmode="stack", height=520, xaxis_title="Citations, 2014–2025", yaxis_showgrid=False)

    rec = d.assign(pct=100 * d.facilities_cited_2plus / d.facilities_cited).nlargest(15, "violations")
    rec = rec.sort_values("pct")
    fig2 = go.Figure(go.Bar(
        y=rec.violation_category, x=rec.pct, orientation="h", marker=dict(color=theme.SERIES[0]),
        customdata=rec[["facilities_cited_2plus", "facilities_cited"]],
        hovertemplate=("%{y}<br>%{x:.0f}% of cited facilities were cited at 2+ inspections "
                       "(%{customdata[0]:,} of %{customdata[1]:,})<extra></extra>"),
    ))
    fig2.update_layout(height=520, xaxis=dict(title="% of cited facilities cited again", ticksuffix="%"),
                       yaxis_showgrid=False)
    return fig, fig2


def layout(**_):
    return html.Div([
        html.H1("What are the most common and most recurring violations?", className="page-title"),
        html.P("Starter page for the Q1 team. Permit-status and nonprofit (fee-exempt proxy) analyses still to come.",
               className="page-lede"),
        html.Div(className="grid grid-2", children=[
            html.Div(className="card", children=[
                section("Most common violation types", "Top 15, stacked by severity"),
                dcc.Graph(id="q1-common", config=theme.GRAPH_CONFIG)]),
            html.Div(className="card", children=[
                section("Which violations recur at the same facility?",
                        "Of facilities ever cited for the type, the share cited at two or more inspections"),
                dcc.Graph(id="q1-recur", config=theme.GRAPH_CONFIG)]),
        ]),
    ])


# Figures are built in a callback (not in layout) so they follow the light/dark theme.
@callback(Output("q1-common", "figure"), Output("q1-recur", "figure"), Input("theme", "data"))
def _render(dark):
    try:
        fig, fig2 = _figures(data.q1_category_summary())
    except DataUnavailable as e:
        fig = fig2 = go.Figure(layout=dict(title=str(e)))
    return theme.themed(fig, dark), theme.themed(fig2, dark)
