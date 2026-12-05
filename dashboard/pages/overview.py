"""Landing page: project question, headline numbers, one card per research question."""
import dash
from dash import dcc, html

from dashboard import data
from dashboard.components import fmt_int, page_header, panel, stat, stat_strip
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/", name="Overview", title="Pittsburgh Food Safety")


def _question(num, title, question, finding_label, finding, finding_note, href, cta):
    return html.Div(className="card question-card", children=[
        html.Div(f"Research question {num}", className="q-num"),
        html.H3(title),
        html.P(question),
        html.Div(className="finding", children=stat(finding_label, finding, finding_note)),
        dcc.Link([cta, html.Span(className="icon icon-arrow")], href=href, className="link-arrow"),
    ])


def layout(**_):
    try:
        k = data.overview_kpis()
        q1 = data.q1_category_summary().iloc[0]
        q2 = data.q2_ranked_group_rates()
        if q2.empty:
            q2_group = "No eligible group"
            q2_note = f"No group has at least {data.Q2_MIN_ROUTINE_INSPECTIONS} routine inspections."
        else:
            q2_top = q2.iloc[-1]
            q2_group = q2_top.category_group
            q2_note = f"{q2_top.rate:.2f} violations per routine inspection"
        r, m = data.unit_rates("area", data.Filters.from_inputs(None, True, None, None))
        top_area = r[r.sufficient].sort_values("smoothed", ascending=False).iloc[0]
    except DataUnavailable as e:
        return html.Div(str(e), className="card empty")

    return html.Div([
        page_header(
            f"Allegheny County · {k['first_date']:%b %Y} to {k['last_date']:%b %Y}",
            "Where and why do Pittsburgh food facilities fail inspections?",
            "Health Department inspection and violation records joined to City of Pittsburgh neighborhood "
            "boundaries, to find recurring food safety problems and how they vary by violation type, facility "
            "type and place."),
        stat_strip([
            stat("Inspections", fmt_int(k["inspections"])),
            stat("Violations cited", fmt_int(k["violations"])),
            stat("Facilities", fmt_int(k["facilities"]), "county-wide"),
            stat("Within city limits", fmt_int(k["city_facilities"]), f"{k['neighborhoods']} neighborhoods"),
            stat("City violation rate", f"{m:.2f}", "per routine inspection"),
        ]),
        html.Div(className="grid grid-3", children=[
            _question(1, "Common and recurring violations",
                      "Which violations are most common, which recur at the same facility, and do they relate to "
                      "permit or nonprofit status?",
                      "Most common violation", q1.violation_category, f"{int(q1.violations):,} citations",
                      "/q1", "Explore violations"),
            _question(2, "Facility types",
                      "How do routine violation rates and violation mixes differ across facility categories?",
                      "Highest eligible routine rate", q2_group, q2_note,
                      "/q2", "Explore facility types"),
            _question(3, "Neighborhoods",
                      "How do violation rates differ across neighborhoods, and do violation types cluster "
                      "geographically once inspection frequency is accounted for?",
                      "Highest area rate", top_area["name"], f"{top_area.smoothed:.2f} per inspection (smoothed)",
                      "/q3", "Open the neighborhood map"),
        ]),
        panel("About the data", children=[
            html.Ul(className="notes", children=[
                html.Li("WPRDC food facility inspections and violations (2014 to July 2025), geocoded facilities, "
                        "and City of Pittsburgh neighborhood boundaries."),
                html.Li("Built from the cleaned staging tables: test records removed, types and times fixed, keys "
                        "enforced. Every quality check is logged in meta.dq_log."),
                html.Li("A violation is a row rated V. Rows rated N are excluded until their meaning is confirmed."),
                html.Li("Neighborhood results cover facilities inside City of Pittsburgh boundaries only."),
                html.Li("Nonprofit status comes from the 2025-present inspections file, matched to facilities by name "
                        "and address."),
                html.Li(["Definitions and statistical methods are on the ", dcc.Link("Methods", href="/methods"),
                         " page."]),
            ]),
        ]),
    ])
