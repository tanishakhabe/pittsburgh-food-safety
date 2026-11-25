"""Methods: data lineage, definitions and the statistics behind each view."""
import dash
from dash import dcc, html

from dashboard import data
from dashboard.components import page_header

dash.register_page(__name__, path="/methods", name="Methods", title="Methods · Pittsburgh Food Safety", order=99)

SECTIONS = [("pipeline", "Data pipeline"), ("definitions", "Definitions"), ("rates", "Rates and smoothing"),
            ("funnel", "Inspection frequency"), ("lq", "Violation mix"), ("clustering", "Spatial clustering"),
            ("limits", "Limitations")]


def _h(id_, text):
    return html.H2(text, id=id_)


def layout(**_):
    n = data.MIN_INSPECTIONS
    return html.Div([
        page_header("Reference", "Methods and definitions",
                    "How the data is prepared and what each number on the dashboard means."),
        html.Div(className="methods-layout", children=[
            html.Nav(className="toc", children=[html.A(t, href=f"#{i}") for i, t in SECTIONS]),
            html.Div(className="card prose", style={"maxWidth": "none", "padding": "28px 32px"}, children=[
                html.Div(className="prose", children=[
                    _h("pipeline", "Data pipeline"),
                    html.P("Every view reads from the serving schema, which is rebuilt from the cleaned staging "
                           "tables. The dashboard connects with a read-only session and never writes."),
                    html.Div(className="pipeline", children=[
                        html.Div([html.Div("raw", className="k"),
                                  html.Div("WPRDC extracts loaded as published", className="v")]),
                        html.Div([html.Div("staging", className="k"),
                                  html.Div("Cleaned by the pipeline notebook; checks in meta.dq_log", className="v")]),
                        html.Div([html.Div("serving", className="k"),
                                  html.Div("Dimensions, facts and per-question marts (serving/*.sql)", className="v")]),
                        html.Div([html.Div("dashboard", className="k"),
                                  html.Div("Cached queries, statistics computed on request", className="v")]),
                    ]),

                    _h("definitions", "Definitions"),
                    html.Dl([
                        html.Dt("Violation"),
                        html.Dd("A violation row rated V. Rows rated N are excluded until the team confirms what N "
                                "means."),
                        html.Dt("Routine inspection"),
                        html.Dd("An initial or periodic inspection. Complaint visits, foodborne-illness "
                                "investigations and re-inspections happen because something is already wrong, so "
                                "including them inflates rates where problems get reported. Views default to routine "
                                "inspections only."),
                        html.Dt("Severity"),
                        html.Dd("The Health Department's high, medium or low rating of the violated item. Unknown "
                                "means the source left it blank."),
                        html.Dt("Repeat violation"),
                        html.Dd("The same violation type cited at the facility's previous inspection."),
                        html.Dt("Neighborhood and area"),
                        html.Dd("Facilities are placed in a City of Pittsburgh neighborhood by point-in-polygon. "
                                "Areas group the 90 neighborhoods into 15 larger districts (serving/area_groups.csv)."),
                    ]),

                    _h("rates", "Rates and smoothing"),
                    html.P(["The rate is ", html.B("violations per inspection"), ", so a neighborhood inspected more "
                            "often is not penalized for it. Rates for places with few inspections are noisy, so the "
                            "map shows an ", html.B("empirical-Bayes smoothed"), " rate (gamma-Poisson): a place with "
                            "thousands of inspections keeps its own rate, while one with a handful is pulled toward "
                            "the city average."]),
                    html.P(f"A neighborhood needs at least {n} inspections in the current filters to get a rate; "
                           "below that it is shown in grey."),

                    _h("funnel", "Accounting for inspection frequency"),
                    html.P("The funnel plot puts each neighborhood's raw rate against its number of inspections. The "
                           "lines are 95% and 99.8% limits around the city rate. Violations arrive in bunches (one "
                           "bad inspection often has several), which makes counts more variable than a Poisson model "
                           "assumes. The limits and confidence intervals are therefore widened by the dispersion "
                           "index, the variance-to-mean ratio of violations per inspection (about 3.3)."),
                    html.P("A neighborhood is flagged above or below the city only when it falls outside the 95% "
                           "limits."),

                    _h("lq", "Violation mix"),
                    html.P(["The ", html.B("location quotient"), " compares a neighborhood's share of a violation "
                            "type with the city-wide share. LQ = 2 means the type makes up twice as large a share of "
                            "the neighborhood's violations as it does city-wide. Cells are colored only when the "
                            "adjusted standardized residual of the neighborhood by violation-type table has |z| ≥ 2."]),

                    _h("clustering", "Spatial clustering"),
                    html.P(["Neighbors are neighborhoods whose boundaries touch, with a 20 m tolerance for "
                            "digitizing gaps. ", html.B("Global Moran's I"), " measures whether neighboring places "
                            "tend to look alike across the whole city: above 0 means clustering."]),
                    html.P([html.B("Local Moran's I (LISA)"), " compares each neighborhood with the average of its "
                            "neighbors. A hot spot is a high-rate neighborhood surrounded by high-rate neighbors; a "
                            "cold spot is low among low. Both statistics use 999 random permutations for "
                            "significance (p < 0.05)."]),

                    _h("limits", "Limitations"),
                    html.Ul([
                        html.Li("Neighborhood results cover only facilities inside city limits, about 11,000 of "
                                "30,000 county facilities."),
                        html.Li("With about 75 local tests, a few hot or cold spots are expected by chance alone."),
                        html.Li("Single-year views leave many neighborhoods below the inspection minimum."),
                        html.Li("Nonprofit status is approximated by fee-exempt facility categories."),
                        html.Li("Inspection intensity and inspector practice may differ by area; rates describe "
                                "what was cited, not underlying risk."),
                    ]),
                    html.P(["Back to the ", dcc.Link("neighborhood map", href="/q3"), "."],
                           style={"marginTop": "24px"}),
                ]),
            ]),
        ]),
    ])
