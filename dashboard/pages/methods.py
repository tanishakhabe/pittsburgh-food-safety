"""Methods: data lineage, definitions and the statistics behind each view."""
import dash
from dash import dcc, html

from dashboard import data
from dashboard.components import page_header

dash.register_page(__name__, path="/methods", name="Methods", title="Methods · Pittsburgh Food Safety", order=99)

SECTIONS = [("pipeline", "Data pipeline"), ("definitions", "Definitions"), ("q1", "Violations and permits"),
            ("rates", "Rates and smoothing"),
            ("funnel", "Inspection frequency"), ("mix", "Facility mix"), ("lq", "Violation types"), ("multiple", "Multiple testing"),
            ("clustering", "Spatial clustering"), ("limits", "Limitations")]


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
                        html.Dd("The same violation type cited at the facility's previous inspection (any purpose)."),
                        html.Dt("Neighborhood and area"),
                        html.Dd("Facilities are placed in a City of Pittsburgh neighborhood by point-in-polygon. "
                                "Areas group the 90 neighborhoods into 15 larger districts (serving/area_groups.csv)."),
                    ]),

                    _h("q1", "Violations, recurrence, permits and nonprofits (Q1)"),
                    html.P("Most-common counts include every citation, whatever the inspection purpose. Each type "
                           "is cited at most once per inspection, so a type's citations at routine inspections "
                           "divided by all routine inspections is the share of inspections that cite it. Rates "
                           "are violations per routine inspection, county-wide."),
                    html.Dl([
                        html.Dt("Recurrence at the next inspection"),
                        html.Dd("For every routine inspection that cites a type and is followed by another routine "
                                "inspection of the same facility: does that next inspection cite it again? This is "
                                "compared with the share of all routine inspections (that have a previous one) "
                                "citing the type. Their ratio says how much more likely the type is once a facility "
                                "has been cited for it."),
                        html.Dt("Facilities with repeated citations"),
                        html.Dd("Facilities cited for the type at two or more inspections of any purpose. It is a "
                                "count, so common types rank high; the label gives the share of facilities ever "
                                "cited for the type."),
                        html.Dt("Permit status"),
                        html.Dd(["Three views. ", html.B("Inspection outcome"), ": the placard given at the end of "
                                 "the inspection. The placard follows from the violations found, so this association "
                                 "is partly built in. ", html.B("Before enforcement"), ": routine inspections before "
                                 "a facility's first Consumer Alert, Ordered To Close or Imminent Hazard closure "
                                 "(at an inspection of any purpose), against all routine inspections of facilities "
                                 "never given one. Permit denials and unpaid-fee or no-entry closures are "
                                 "administrative and not counted. ", html.B("Current status"), ": the facility's "
                                 "status code today. WPRDC documents 1 = active and 7 = out of business; the other "
                                 "codes are undocumented."]),
                        html.Dt("Nonprofit status"),
                        html.Dd("The 2014 to 2025 files have no nonprofit field. WPRDC's 2025-present inspections "
                                "file does, but its IDs do not match, so serving/fetch_nonprofit.py matches "
                                "facilities on normalized name, street number, street, zip and opening date, and "
                                "keeps only unambiguous matches. The flag is a 2025 snapshot applied to each "
                                "facility's whole history."),
                    ]),
                    html.P(["A facility's inspections are not independent, so rate intervals treat facilities as "
                            "clusters (ratio-estimator standard error over facility totals). Levels with fewer than "
                            f"{data.Q1_MIN_FACILITIES} facilities get no interval. Nonprofits are mostly schools "
                            "and care homes, and facilities now out of business were inspected in earlier years, so "
                            "raw comparisons mix in facility type and time. Rate ratios are therefore ",
                            html.B("Mantel–Haenszel"), " estimates within each facility group and year, with a 95% "
                            f"interval from {data.BOOT_REPS:,} bootstrap resamples of facilities."]),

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
                           "limits. The 99.8% limits are the stricter line to use when scanning all neighborhoods "
                           "at once."),
                    html.P(["Rates already divide by the number of inspections. To show whether some places are ",
                            html.Em("inspected"), " more often, the dashboard also reports ",
                            html.B("inspection frequency"), ": inspections (routine only, if that filter is on) per "
                            "facility-year, where a facility counts in a year if it had any inspection that year. "
                            "The frequency panel plots it against the smoothed rate and reports the Spearman rank "
                            "correlation across neighborhoods with enough inspections. A strong correlation would "
                            "mean that frequency and the violation rate move together, so rate differences could "
                            "partly reflect how areas are inspected."]),

                    _h("mix", "Adjusting for facility mix"),
                    html.P(["Facility types differ in how many violations they get: full-service restaurants "
                            "average about 5 per routine inspection, while schools, bars and mobile vendors average "
                            "about 1.4 to 2.2. A neighborhood full of restaurants can therefore look worse only "
                            "because of what is there. The ", html.B("Facility mix: Adjust rates"), " switch uses ",
                            html.B("indirect standardization"), ". Each neighborhood's expected violations are its "
                            "inspections in each facility group and year, times the city rate for that group and "
                            "year. The mix ratio is observed violations divided by expected (1.2 = 20% more than "
                            "its facilities predict). The adjusted rate is the city rate times that ratio, smoothed, "
                            "tested and drawn in the funnel plot the same way as the raw rate, with “mix-weighted "
                            "inspections” (expected violations divided by the city rate) in place of inspections."]),
                    html.P("The Q3a answer reports both versions whatever the switch says, and lists the "
                           "neighborhoods whose flag changes. Violation-type views are not mix-adjusted; filter to one "
                           "facility group to compare like with like there."),

                    _h("lq", "Violation types: two measures"),
                    html.P("The “Violation types as” control switches every violation-type view (map, "
                           "heatmap, clustering, profile and comparison) between two measures that answer different "
                           "questions:"),
                    html.Dl([
                        html.Dt("Share of violations (the mix)"),
                        html.Dd(["The ", html.B("location quotient"), " compares a type's share of a "
                                 "neighborhood's violations with its city-wide share. LQ = 2 means the type makes up "
                                 "twice as large a share there. The mix does not depend on how often a place is "
                                 "inspected, but a place with twice the city rate of every type has LQ = 1 "
                                 "throughout. Tested with the adjusted standardized residual of the neighborhood by "
                                 "type table."]),
                        html.Dt("Per inspection"),
                        html.Dd(["Citations of the type per inspection, smoothed with the same empirical-Bayes "
                                 "method as the overall rate (a separate prior for each type), shown per 100 "
                                 "inspections and as a ", html.B("rate ratio"), " to the city rate for that type. "
                                 "Tested against the city rate with the overall dispersion index. Citations of a "
                                 "single type are less bunched than all violations together, so this test is "
                                 "conservative."]),
                    ]),

                    _h("multiple", "Multiple testing"),
                    html.P(["Each view runs many tests at once: about 2,500 neighborhood by type cells, 33 types for "
                            "clustering, about 75 local cluster tests. At p < 0.05 about 1 in 20 tests where nothing "
                            "is going on would come up “significant” anyway: roughly 120 heatmap cells by "
                            "chance alone. Every family is therefore corrected with the ",
                            html.B("Benjamini–Hochberg false discovery rate"), " (FDR): a result is shown as "
                            f"significant when its q-value is below {data.FDR_ALPHA:g}, so about 1 in 20 of the "
                            "results ", html.Em("shown"), " is expected to be a false discovery. Hovers show both p and "
                            "q."]),
                    html.P("The families are: every cell of the neighborhoods (or areas) with enough inspections, "
                           "even when the heatmap shows only the 40 busiest; the 33 types in the clustering chart; "
                           "and the units on the map in a hot-spot view. The funnel-plot flags are not "
                           "FDR-corrected (use the 99.8% limits for that)."),

                    _h("clustering", "Spatial clustering"),
                    html.P(["Neighbors are neighborhoods whose boundaries touch, with a 20 m tolerance for "
                            "digitizing gaps. ", html.B("Global Moran's I"), " measures whether neighboring places "
                            "tend to look alike across the whole city: above 0 means clustering. For a violation "
                            "type it is computed on the selected measure (raw share, or smoothed rate per "
                            "inspection)."]),
                    html.P([html.B("Local Moran's I (LISA)"), " compares each neighborhood with the average of its "
                            "neighbors. A hot spot is a high-rate neighborhood surrounded by high-rate neighbors; a "
                            "cold spot is low among low. Both statistics use 9,999 random permutations, which are "
                            "needed for FDR correction to work: with 999 the smallest possible p-value (0.001) is "
                            "above the strictest Benjamini–Hochberg threshold for 75 tests (0.05 / 75)."]),

                    _h("limits", "Limitations"),
                    html.Ul([
                        html.Li("Neighborhood results cover only facilities inside city limits, about 11,000 of "
                                "30,000 county facilities."),
                        html.Li("FDR correction controls the share of false discoveries but costs power: with only "
                                "15 areas, few area-level results can reach significance."),
                        html.Li("Single-year views leave many neighborhoods below the inspection minimum."),
                        html.Li("Nonprofit status is known only for facilities still operating in 2025 and is assumed "
                                "unchanged since 2014."),
                        html.Li("Inspection frequency counts only facilities inspected in a given year, because the "
                                "data has no reliable record of which facilities were open. Inspector practice may "
                                "also differ by area: rates describe what was cited, not underlying risk."),
                        html.Li("Facility-mix adjustment uses 13 facility groups, so differences within a group "
                                "(e.g. a fine-dining restaurant vs. a pizza counter) remain. Violation-type views are "
                                "not mix-adjusted; use the facility-group filter to compare like with like."),
                        html.Li("Facility dots and facility cards show one facility's raw record. With a handful of "
                                "inspections a facility's rate is noisy and is not smoothed; read it next to its "
                                "inspection count and group average."),
                    ]),
                    html.P(["Back to the ", dcc.Link("neighborhood map", href="/q3"), "."],
                           style={"marginTop": "24px"}),
                ]),
            ]),
        ]),
    ])
