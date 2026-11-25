"""Reusable layout pieces so every page looks and filters the same way."""
from __future__ import annotations

from dash import dcc, html

from dashboard import data


def kpi(label: str, value, note: str | None = None, id: str | None = None):
    value_div = html.Div(value, className="kpi-value", id=id) if id else html.Div(value, className="kpi-value")
    kids = [html.Div(label, className="kpi-label"), value_div]
    if note:
        kids.append(html.Div(note, className="kpi-note"))
    return html.Div(kids, className="card")


def section(title: str, sub: str | None = None):
    kids = [html.H2(title, className="section")]
    if sub:
        kids.append(html.P(sub, className="section-sub"))
    return html.Div(kids)


def fmt_int(x) -> str:
    return "–" if x is None or x != x else f"{int(x):,}"


def filter_bar(prefix: str):
    """Global filter row. Component ids: {prefix}-years, -routine, -severity, -groups.

    Read them in a callback with data.Filters.from_inputs(years, routine, severity, groups).
    """
    lo, hi = data.year_bounds()
    return html.Div(className="card filterbar", children=[
        html.Div(className="filter filter-years", children=[
            html.Label("Years", className="flabel"),
            dcc.RangeSlider(id=f"{prefix}-years", min=lo, max=hi, step=1, value=[lo, hi],
                            marks={y: {"label": f"'{str(y)[2:]}"} for y in range(lo, hi + 1)},
                            allowCross=False, updatemode="mouseup"),
        ]),
        html.Div(className="filter", children=[
            html.Label("Inspection type", className="flabel"),
            dcc.Checklist(id=f"{prefix}-routine", options=[{"label": " Routine inspections only", "value": "routine"}],
                          value=["routine"]),
            html.Span("Complaint visits and re-inspections inflate rates", className="filter-help"),
        ]),
        html.Div(className="filter", style={"minWidth": "200px"}, children=[
            html.Label("Severity", className="flabel"),
            dcc.Dropdown(id=f"{prefix}-severity", multi=True, clearable=True, placeholder="All severities",
                         options=[{"label": s.title(), "value": s} for s in ("high", "medium", "low", "unknown")]),
        ]),
        html.Div(className="filter", style={"minWidth": "240px", "flex": "0 1 320px"}, children=[
            html.Label("Facility group", className="flabel"),
            dcc.Dropdown(id=f"{prefix}-groups", multi=True, placeholder="All facility groups",
                         options=data.category_groups()),
        ]),
    ])
