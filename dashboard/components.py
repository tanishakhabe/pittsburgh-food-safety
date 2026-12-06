"""Reusable layout pieces so every page looks and filters the same way.

Building blocks
  page_header(eyebrow, title, lede)   top of every page
  stat(label, value, note)            one number; put several in a .stat-strip card
  panel(title, sub, children, ...)    a card with a header row (title left, actions right)
  filter_bar(prefix)                  shared filter row (years, routine, severity, facility group)
"""
from __future__ import annotations

from dash import dcc, html

from dashboard import data


def page_header(eyebrow: str, title: str, lede=None, badge: str | None = None, aside=None):
    head = [html.Div(eyebrow, className="eyebrow")]
    title_row = [html.H1(title, className="page-title")]
    if badge:
        title_row.append(html.Span(badge, className="badge"))
    head.append(html.Div(title_row, className="title-row"))
    if lede:
        head.append(html.P(lede, className="page-lede"))
    kids = [html.Div(head, className="page-header-main")]
    if aside is not None:
        kids.append(html.Div(aside, className="page-header-aside"))
    return html.Header(kids, className="page-header")


def stat(label: str, value, note: str | None = None, id: str | None = None):
    kids = [html.Div(label, className="stat-label"),
            html.Div(value, className="stat-value", **({"id": id} if id else {}))]
    if note:
        kids.append(html.Div(note, className="stat-note"))
    return html.Div(kids, className="stat")


def stat_strip(items, id: str | None = None):
    return html.Div(items, className="card stat-strip", **({"id": id} if id else {}))


def kpi(label: str, value, note: str | None = None, id: str | None = None):
    """Single stat in its own card (kept for the Q1/Q2 starter pages)."""
    return html.Div(stat(label, value, note, id), className="card card-stat")


def panel(title: str | None = None, sub=None, children=None, actions=None, className: str = "", **kw):
    # Compare with None, not truthiness: Dash components define __len__, so an empty placeholder
    # like html.Span(id="...") that a callback fills later is falsy and would be dropped.
    kids = []
    if title is not None or actions is not None:
        head = [html.Div([html.H2(title, className="panel-title") if title is not None else None,
                          html.P(sub, className="panel-sub") if sub is not None else None],
                         className="panel-heading")]
        if actions is not None:
            head.append(html.Div(actions, className="panel-actions"))
        kids.append(html.Div(head, className="panel-head"))
    kids += children if isinstance(children, list) else [children]
    return html.Section(kids, className=f"card panel {className}".strip(), **kw)


def section(title: str, sub: str | None = None):
    """Title + optional subtitle without a card (legacy helper)."""
    return html.Div([html.H2(title, className="panel-title"),
                     html.P(sub, className="panel-sub") if sub else None], className="panel-heading")


def fmt_int(x) -> str:
    return "–" if x is None or x != x else f"{int(x):,}"


def filter_bar(prefix: str, extra=None, collapse: bool = False):
    """Global filter row. Component ids: {prefix}-years, -routine, -severity, -groups.

    Read them in a callback with data.Filters.from_inputs(years, routine, severity, groups).
    `extra` is an optional list of page-specific .filter elements appended to the row.
    `collapse=True` keeps only the years visible; the other filters sit behind a "Filters" toggle whose
    summary line is the element {prefix}-filter-summary (fill it from a callback).
    """
    lo, hi = data.year_bounds()
    years = html.Div(className="filter filter-years", children=[
        html.Label("Years", className="flabel"),
        dcc.RangeSlider(id=f"{prefix}-years", min=lo, max=hi, step=1, value=[lo, hi],
                        marks={y: {"label": f"'{str(y)[2:]}"} for y in range(lo, hi + 1)},
                        allowCross=False, updatemode="mouseup"),
    ])
    rest = _other_filters(prefix, extra)
    if collapse:
        return html.Div(className="card filterbar filterbar-collapsed", children=[
            years,
            html.Details(className="more-filters", children=[
                html.Summary([html.Span("Filters", className="more-filters-label"),
                              html.Span(id=f"{prefix}-filter-summary", className="more-filters-summary")]),
                html.Div(rest, className="more-filters-body"),
            ]),
        ])
    return html.Div(className="card filterbar", children=[years, *rest])


def _other_filters(prefix: str, extra=None) -> list:
    return [
        html.Div(className="filter filter-switch", title="Complaint visits and re-inspections happen because "
                 "something is already wrong, so including them inflates rates.", children=[
            html.Label("Inspections", className="flabel"),
            dcc.Checklist(id=f"{prefix}-routine", className="switch",
                          options=[{"label": "Routine only", "value": "routine"}], value=["routine"]),
        ]),
        html.Div(className="filter", children=[
            html.Label("Severity", className="flabel"),
            dcc.Dropdown(id=f"{prefix}-severity", multi=True, clearable=True, placeholder="All severities",
                         options=[{"label": s.title(), "value": s} for s in ("high", "medium", "low", "unknown")]),
        ]),
        html.Div(className="filter filter-wide", children=[
            html.Label("Facility group", className="flabel"),
            dcc.Dropdown(id=f"{prefix}-groups", multi=True, placeholder="All facility groups",
                         options=data.category_groups()),
        ]),
        *(extra or []),
    ]
