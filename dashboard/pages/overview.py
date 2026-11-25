"""Landing page: project question, headline numbers, one teaser per research question."""
import dash
from dash import dcc, html

from dashboard import data
from dashboard.components import fmt_int, kpi
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/", name="Overview", title="Pittsburgh Food Safety")


def _teaser(title, question, stat, stat_note, href):
    return html.Div(className="card teaser", children=[
        html.H3(title), html.P(question),
        html.Div(stat, className="stat"), html.Div(stat_note, className="kpi-note"),
        html.Div(dcc.Link("Open →", href=href), style={"marginTop": "10px"}),
    ])


def layout(**_):
    try:
        k = data.overview_kpis()
        q1 = data.q1_category_summary().iloc[0]
        q2 = data.q2_group_summary().assign(rate=lambda d: d.routine_violations / d.routine_inspections)
        q2 = q2[q2.routine_inspections >= 200].sort_values("rate", ascending=False).iloc[0]
        r, m = data.unit_rates("area", data.Filters.from_inputs(None, True, None, None))
        top_area = r[r.sufficient].sort_values("smoothed", ascending=False).iloc[0]
    except DataUnavailable as e:
        return html.Div(str(e), className="card empty")

    return html.Div([
        html.H1("Where and why do Pittsburgh food facilities fail inspections?", className="page-title"),
        html.P("We integrate Allegheny County Health Department inspection and violation records with City of "
               "Pittsburgh neighborhood boundaries to find recurring food safety problems and see how inspection "
               "outcomes vary by violation type, facility type and place.", className="page-lede"),
        html.Div(className="grid grid-kpi", children=[
            kpi("Inspections", fmt_int(k["inspections"]), f"{k['first_date']:%b %Y} – {k['last_date']:%b %Y}"),
            kpi("Violations cited", fmt_int(k["violations"]), "rating V, cleaned"),
            kpi("Facilities", fmt_int(k["facilities"]), "Allegheny County"),
            kpi("In a city neighborhood", fmt_int(k["city_facilities"]), f"across {k['neighborhoods']} neighborhoods"),
            kpi("City-wide rate", f"{m:.2f}", "violations per routine inspection"),
        ]),
        html.Div(className="grid grid-3", children=[
            _teaser("Q1 · Common & recurring violations",
                    "Which violations are most common, which recur at the same facility, and do they relate to "
                    "permit or nonprofit status?",
                    q1.violation_category, f"most common · {int(q1.violations):,} citations", "/q1"),
            _teaser("Q2 · Facility types",
                    "How do violations differ across facility categories, and which types have the most on average?",
                    q2.category_group, f"highest routine rate · {q2.rate:.2f} per inspection", "/q2"),
            _teaser("Q3 · Neighborhoods",
                    "How do violation rates differ across neighborhoods, and do violation types cluster "
                    "geographically once inspection frequency is accounted for?",
                    top_area["name"], f"highest smoothed area rate · {top_area.smoothed:.2f} per inspection", "/q3"),
        ]),
        html.Div(className="card", children=[
            html.H2("Data notes", className="section"),
            html.Ul(className="notes", children=[
                html.Li("Sources: WPRDC food facility inspections and violations (2014 – Jul 2025), geocoded "
                        "facilities, and City of Pittsburgh neighborhood boundaries."),
                html.Li("Built from the cleaned staging tables (test accounts removed, types and times fixed, "
                        "keys enforced). See meta.dq_log for every quality check."),
                html.Li("Violations count only rows with rating V. Rows rated N are excluded until their meaning "
                        "is confirmed."),
                html.Li("Neighborhood results cover facilities inside City of Pittsburgh boundaries only."),
                html.Li("Nonprofit status is not in the source data; fee-exempt facility categories are used as "
                        "a proxy."),
            ]),
        ]),
    ])
