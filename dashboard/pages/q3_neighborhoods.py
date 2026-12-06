"""Q3 - Neighborhood Explorer.

How do violation rates differ across Pittsburgh neighborhoods, and do violation
types cluster geographically, accounting for inspection frequency?

The page opens with the explorer (map + profile), then one section per sub-question, each led by a
plain-language answer computed from the current filters: Q3a rates (inspection frequency and facility mix),
Q3b clustering of violation types, Q3c Downtown vs. Oakland.

All views are linked through one selection store (q3-selected): clicking the map,
searching, clicking a funnel dot, a table row or a heatmap row selects that unit.
The map shows high-violation restaurants by default (Restaurants: High violations / All / Off);
hovering a dot shows that facility's record and most cited violation types. Clicking a dot,
picking one in the restaurant search, or selecting one in the profile's "Highest-violation
restaurants" list opens the facility card (q3-facility) with its inspection history.

Detail views (frequency scatter, full ranking, violation-mix heatmap) sit behind a tab or a
collapsed <details> panel so the page leads with the map and the answers.
"""
from __future__ import annotations

import dataclasses
import math

import dash
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, callback, clientside_callback, ctx, dash_table, dcc, html, no_update

from dashboard import data, theme
from dashboard.components import filter_bar, fmt_int, page_header, panel, stat
from dashboard.db import DataUnavailable

dash.register_page(__name__, path="/q3", name="Neighborhoods", title="Neighborhoods · Pittsburgh Food Safety")

PGH_CENTER = {"lat": 40.4406, "lon": -79.9959}
PGH_ZOOM = 11.2
FILTER_INPUTS = [Input("q3-years", "value"), Input("q3-routine", "value"),
                 Input("q3-severity", "value"), Input("q3-groups", "value"), Input("q3-mix", "value")]
MODES = [{"label": "Color by violation rate", "value": "rate"},
         {"label": "Color by high severity", "value": "high"},
         {"label": "Color by one violation type", "value": "category"},
         {"label": "Color by hot spots", "value": "hotspots"}]
HOT_RATE = "__rate__"
PLAY_INTERVAL_MS = 1400   # time on each year; the color blend takes ~45% of it
PLAY_LABEL = [html.Span(className="icon icon-play")]
STOP_LABEL = [html.Span(className="icon icon-stop")]
LISA_COLORS = {"Hot spot": theme.ABOVE, "Cold spot": theme.BELOW, "High among low": "#ee8f8b",
               "Low among high": theme.BLUE[300], "Not significant": theme.DIV_NEUTRAL}
FAC_SCALE = [[0.0, "#fde3d6"], [0.5, "#eb6834"], [1.0, "#8f3410"]]   # 2nd sequential context = orange
LQ_CLIP = 1.5   # log2 scale: ±1.5 ≈ 0.35× … 2.8× the city value
RATIO_TICKS = dict(tickvals=[-1.5, -1, 0, 1, 1.5], ticktext=["0.35×", "0.5×", "same", "2×", "2.8×"])
MEASURE_OPTIONS = [{"label": "Share of violations", "value": "share"},
                   {"label": "Per inspection", "value": "rate"}]
FDR_NOTE = f"FDR q < {data.FDR_ALPHA:g}"
QUIET = {**theme.GRAPH_CONFIG, "displayModeBar": False}   # no Plotly toolbar: less chrome on a busy page
FUNNEL_SUB = "Dots outside the dashed lines differ from the city average by more than chance."
INTENSITY_SUB = "Each dot is a neighborhood. If inspecting more found more, the dots would rise to the right."
# "High violations" facility layer: enough inspections to trust the rate, and well above the facility's own group
HIGH_MIN_INSPECTIONS = 5
HIGH_RATIO = 1.5
POINT_OPTIONS = [{"label": "Worst restaurants", "value": "high"},
                 {"label": "All", "value": "all"},
                 {"label": "None", "value": "off"}]
FAC_SEARCH_LIMIT = 40


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def layout(**_):
    try:
        cats = data.violation_categories()
        filters = filter_bar("q3", collapse=True, extra=[
            html.Div(className="filter filter-switch", children=[
                html.Label("Show", className="flabel"),
                dcc.RadioItems(id="q3-level", className="segmented", value="neighborhood", inline=True,
                               options=[{"label": "Neighborhoods", "value": "neighborhood"},
                                        {"label": "Areas", "value": "area"}])]),
            html.Div(
                className="filter filter-switch",
                title="Compare each place with the rate its own mix of facility types would have at city rates "
                      "(same facility group, same year). Removes differences that come only from, say, having "
                      "more full-service restaurants.",
                children=[html.Label("Facility mix", className="flabel"),
                          dcc.Checklist(id="q3-mix", className="switch", value=[],
                                        options=[{"label": "Adjust rates", "value": "on"}])])])
    except DataUnavailable as e:
        return html.Div(className="card empty", children=str(e))

    return html.Div([
        page_header(
            "Research question 3", "Violation rates across Pittsburgh neighborhoods",
            "Where violations run higher, and whether that is about the place or how often it is inspected.",
            aside=dcc.Link(["Methods", html.Span(className="icon icon-arrow")], href="/methods",
                           className="link-arrow")),
        filters,

        html.Div(className="grid grid-main", children=[
            html.Section(className="card panel", children=[
                html.Div(className="toolbar", children=[
                    html.Div(className="grow", children=dcc.Dropdown(
                        id="q3-search", placeholder="Search a neighborhood or restaurant\u2026", clearable=True,
                        searchable=True, options=[])),
                    html.Div(className="mode-pick", title="What the neighborhood colors show", children=dcc.Dropdown(
                        id="q3-mode", value="rate", clearable=False, searchable=False, options=MODES)),
                    html.Div(className="filter-inline", title=(
                        "Food facilities on the map. High violations: facilities with at least "
                        f"{HIGH_MIN_INSPECTIONS} inspections and {HIGH_RATIO:g}\u00d7 or more their facility "
                        "group's violation rate. Hover a dot for its violations, click it for its history."),
                        children=dcc.RadioItems(id="q3-points", className="segmented", value="high", inline=True,
                                                options=POINT_OPTIONS)),
                    html.Button(PLAY_LABEL, id="q3-play", className="btn btn-icon", n_clicks=0,
                                title="Play: step through the years one at a time"),
                    dcc.Interval(id="q3-tick", interval=PLAY_INTERVAL_MS, disabled=True),
                    dcc.Store(id="q3-playing", data=False), dcc.Store(id="q3-frames"),
                    dcc.Store(id="q3-frame-i"), dcc.Store(id="q3-play-end"),
                ]),
                html.Div(id="q3-category-wrap", className="toolbar", style={"display": "none"},
                         children=html.Div(className="grow", children=dcc.Dropdown(
                             id="q3-category", options=cats, value=cats[0], clearable=False))),
                html.Div(id="q3-hotvar-wrap", className="toolbar", style={"display": "none"},
                         children=html.Div(className="grow", children=dcc.Dropdown(
                             id="q3-hotvar", clearable=False, value=HOT_RATE,
                             options=[{"label": "Overall violation rate", "value": HOT_RATE}]
                             + [{"label": c, "value": c} for c in cats]))),
                html.Div(className="map-frame", children=[dcc.Loading(
                    type="dot", color=theme.SERIES[0], delay_show=400, children=dcc.Graph(
                        id="q3-map", config={**QUIET, "scrollZoom": True}, style={"height": "600px"})),
                    html.Div(id="q3-year-badge", className="year-badge", style={"display": "none"}, children=[
                        html.Div(id="q3-badge-year", className="yb-year"),
                        html.Div(id="q3-badge-city", className="yb-city")]),
                ]),
                html.Div(id="q3-map-note", className="map-legend-note"),
            ]),
            html.Section(className="card panel", id="q3-profile"),
        ]),

        html.Section(id="q3-facility-wrap", className="card panel facility-card", style={"display": "none"},
                     children=[
                         html.Div(className="panel-head", children=[
                             html.Div(id="q3-facility-head", className="grow"),
                             html.Button("Close", id="q3-facility-close", className="btn", n_clicks=0)]),
                         html.Div(id="q3-facility-body"),
                     ]),

        _subq("Q3a \u00b7 Violation rates", "Do violation rates really differ between neighborhoods?",
              "q3-ans-rates"),
        panel(html.Span("Rate against inspection volume", id="q3-rate-title"),
              html.Span([html.Span(FUNNEL_SUB, id="q3-funnel-sub"),
                         html.Span(INTENSITY_SUB, id="q3-intensity-sub", style={"display": "none"})]),
              actions=dcc.RadioItems(id="q3-rate-view", className="segmented", value="funnel", inline=True,
                                     options=[{"label": "Vs. city average", "value": "funnel"},
                                              {"label": "Inspection frequency", "value": "intensity"}]),
              children=[
                  html.Div(id="q3-funnel-wrap", children=dcc.Graph(
                      id="q3-funnel", config=QUIET, style={"height": "420px"})),
                  html.Div(id="q3-intensity-wrap", style={"display": "none"}, children=dcc.Graph(
                      id="q3-intensity", config=QUIET, style={"height": "420px"})),
              ]),

        html.Details(className="card panel more", children=[
            html.Summary([html.Span("Full ranking", className="more-title"),
                          html.Span("Every neighborhood, highest rate first.", className="more-sub")]),
            dash_table.DataTable(
                  id="q3-table", sort_action="native", page_size=12, style_as_list_view=True,
                  style_table={"overflowX": "auto"},
                  style_data={"whiteSpace": "nowrap", "overflow": "hidden", "textOverflow": "ellipsis"},
                  style_header={"whiteSpace": "nowrap"},
                  style_cell={"fontFamily": theme.FONT, "fontSize": 13, "padding": "8px 7px",
                              "textAlign": "left", "border": "none"},
                  style_cell_conditional=[{"if": {"column_type": "numeric"}, "textAlign": "right",
                                           "fontVariantNumeric": "tabular-nums"},
                                          {"if": {"column_id": "name"}, "maxWidth": "220px"},
                                          {"if": {"column_id": "area"}, "maxWidth": "160px"},
                                          {"if": {"column_id": "rank"}, "width": "30px", "color": theme.MUTED}],
              )]),

        _subq("Q3b \u00b7 Geographic clustering", "Do certain violation types cluster geographically?",
              "q3-ans-cluster"),
        panel("Which violation types cluster", html.Span(id="q3-moran-sub"),
              actions=html.Div(
                  className="filter-inline",
                  title="Share of violations: how a type's share of a place's violations compares with the city "
                        "(the mix, unaffected by how often the place is inspected). Per inspection: how many "
                        "citations of the type each inspection finds there, compared with the city rate. "
                        "Also used by the map's Violation type mode, the profile and Compare.",
                  children=[html.Span("Measure", className="flabel"),
                            dcc.RadioItems(id="q3-measure", className="segmented", value="share", inline=True,
                                           options=MEASURE_OPTIONS)]),
              children=dcc.Graph(id="q3-moran", config=QUIET)),

        html.Details(className="card panel more", children=[
            html.Summary([html.Span(id="q3-heatmap-title", className="more-title"),
                          html.Span(id="q3-heatmap-sub", className="more-sub")]),
            dcc.Graph(id="q3-heatmap", config=QUIET),
        ]),

        _subq("Q3c \u00b7 Downtown vs. Oakland", "How do Downtown and Oakland compare?", "q3-ans-compare"),
        panel("Compare", html.Span(id="q3-compare-sub"),
              actions=html.Button("Downtown vs. Oakland", id="q3-quick", className="btn", n_clicks=0),
              children=[
                  html.Div(className="toolbar", children=html.Div(className="grow", children=dcc.Dropdown(
                      id="q3-compare", multi=True, placeholder="Choose two or three\u2026"))),
                  html.Div(id="q3-compare-out"),
              ]),
        dcc.Store(id="q3-selected"), dcc.Store(id="q3-facility"), dcc.Store(id="q3-facility-opened"),
    ])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _rate_label(f: data.Filters) -> str:
    base = "violations per routine inspection" if f.routine_only else "violations per inspection"
    return base + ", mix-adjusted" if f.adjust_mix else base


def _subq(code: str, question: str, answer_id: str) -> html.Div:
    """Sub-question block: a one-sentence answer and two or three key figures up front; the full
    reasoning with its statistics sits in a collapsed "How we know"."""
    return html.Div(className="subq", children=[
        html.Div(code, className="eyebrow"),
        html.H2(question, className="subq-title"),
        html.P(id=f"{answer_id}-head", className="subq-headline"),
        html.Div(id=f"{answer_id}-figs", className="subq-figs"),
        html.Details(className="how", children=[html.Summary("How we know"),
                                                html.P(id=answer_id, className="subq-answer")]),
    ])


def _figs(*items) -> list:
    """Key figures for a sub-question: (value, label) pairs."""
    return [html.Div([html.Div(v, className="fig-value"), html.Div(lbl, className="fig-label")], className="fig")
            for v, lbl in items]


def _names(r: pd.DataFrame, k: int = 3) -> str:
    """The k units with the most inspections, as an 'A, B and C' list."""
    n = r.nlargest(k, "inspections").name.tolist()
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " and " + n[-1]


def _feature_bounds(level: str, unit):
    for feat in data.geojson(level)["features"]:
        if feat["id"] == unit:
            coords = np.array([pt for poly in _polys(feat["geometry"]) for ring in poly for pt in ring])
            return coords[:, 0].min(), coords[:, 1].min(), coords[:, 0].max(), coords[:, 1].max()
    return None


def _polys(geom):
    return geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]


def _view(level: str, unit):
    if unit is None:
        return PGH_CENTER, PGH_ZOOM
    b = _feature_bounds(level, unit)
    if b is None:
        return PGH_CENTER, PGH_ZOOM
    x0, y0, x1, y1 = b
    span = max(x1 - x0, (y1 - y0) * 1.3, 1e-3)
    zoom = min(13.5, max(11.0, math.log2(675 / span) - 3.0))
    return {"lat": (y0 + y1) / 2, "lon": (x0 + x1) / 2}, zoom


def _short(cat: str, n: int = 24) -> str:
    return cat if len(cat) <= n else cat[: n - 1].rstrip() + "…"


# Violation-type measure ("share" of a unit's violations, or citations "rate" per inspection).
# Values are fractions / per-inspection rates; both display x100 (percent, or per 100 inspections).
def _m_unit(measure: str) -> str:
    return "%" if measure == "share" else " per 100 inspections"


def _m_axis(measure: str) -> str:
    return "Share of violations" if measure == "share" else "Citations per 100 inspections"


def _m_what(measure: str, category: str) -> str:
    return f"share of {category}" if measure == "share" else f"{category} per inspection"


def _m_vs(measure: str) -> str:
    return "vs city share" if measure == "share" else "vs city rate"


def _m_fmt(v, measure: str) -> str:
    """One value of the measure as display text, e.g. '12.3%' or '31.2 per 100 inspections'."""
    return "–" if v is None or v != v else f"{v * 100:.1f}{_m_unit(measure)}"


def _m_ratio_word(measure: str) -> str:
    return "Location quotient" if measure == "share" else "Rate ratio"


def _sig_word(q) -> str:
    return "not testable" if q != q else (f"significant, q = {q:.3g}" if q < data.FDR_ALPHA
                                          else f"not significant, q = {q:.2f}")


def _log_ratio(ratio: pd.Series) -> pd.Series:
    """Color value for a ratio to the city: log2, clipped; a zero ratio maps to the low end."""
    return np.clip(np.log2(ratio.replace(0, np.nan).fillna(2 ** -LQ_CLIP)), -LQ_CLIP, LQ_CLIP)


def _flag_chip(flag: str):
    cls = {"Above city": "chip-above", "Below city": "chip-below", "Within range": "chip-within"}.get(flag, "chip-none")
    return html.Span(flag, className=f"chip {cls}")


def _empty_fig(msg: str, height=300):
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False, font=dict(color=theme.MUTED, size=13), x=0.5, y=0.5,
                       xref="paper", yref="paper")
    fig.update_layout(height=height, xaxis_visible=False, yaxis_visible=False)
    return fig


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------
def _map_figure(level, f, r, m, mode, category, cats, selected, show_points, hotvar=HOT_RATE, measure="share"):
    gj = data.geojson(level)
    ok, thin = r[r.sufficient], r[~r.sufficient]
    fade = 0.5 if show_points in ("high", "all") else 1.0   # restaurant dots on: neighborhoods step back
    fig = go.Figure()

    if mode == "hotspots":
        lisa = (data.lisa_rates(level, f)[0] if hotvar == HOT_RATE
                else data.lisa_category(level, f, hotvar, measure)[0])
        ok = ok.merge(lisa[["unit", "lisa_class", "lisa_p", "lisa_q"]], on="unit", how="left")
        ok["lisa_class"] = ok.lisa_class.fillna("Not significant")
        what = "overall violation rate" if hotvar == HOT_RATE else _m_what(measure, hotvar)
        for cls in data.LISA_CLASSES[::-1]:            # not-significant first so colored units draw on top
            g = ok[ok.lisa_class == cls]
            if g.empty:
                continue
            fig.add_trace(go.Choroplethmap(
                geojson=gj, locations=g.unit, z=np.zeros(len(g)), showscale=False,
                colorscale=[[0, LISA_COLORS[cls]], [1, LISA_COLORS[cls]]],
                marker=dict(line=dict(color=theme.SURFACE, width=0.8),
                            opacity=(0.9 if cls != "Not significant" else 0.6) * fade),
                customdata=np.stack([g.name, g.area, g.smoothed.round(2),
                                     [_fmt(v, ".4f") for v in g.lisa_p], [_fmt(v, ".3f") for v in g.lisa_q]],
                                    axis=-1),
                hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                               f"<b>{cls}</b> for {what}<br>"
                               "Smoothed rate %{customdata[2]} · p = %{customdata[3]} · "
                               "FDR q = %{customdata[4]}<extra></extra>"),
                name=cls,
            ))
    elif mode == "category":
        c = cats[cats.violation_category == category].set_index("unit")
        city = float(c.city_value.iloc[0]) if len(c) else np.nan
        ok = ok.assign(ratio=ok.unit.map(c.ratio), value=ok.unit.map(c.value), q=ok.unit.map(c.q),
                       count=ok.unit.map(c.c).fillna(0))
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=ok.unit, z=_log_ratio(ok.ratio), zmin=-LQ_CLIP, zmax=LQ_CLIP,
            colorscale=theme.DIVERGING, marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.85 * fade),
            customdata=np.stack([ok.name, ok.area, [_fmt(v, ".2f") for v in ok.ratio],
                                 [_m_fmt(v, measure) for v in ok.value], [_sig_word(v) for v in ok.q],
                                 ok["count"].astype(int), ok.inspections.astype(int)], axis=-1),
            hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                           f"<b>{category}</b><br>"
                           f"%{{customdata[3]}} here vs {_m_fmt(city, measure)} city-wide<br>"
                           f"{_m_ratio_word(measure)} %{{customdata[2]}} (%{{customdata[4]}})<br>"
                           "%{customdata[5]:,} citations · %{customdata[6]:,} inspections<extra></extra>"),
            colorbar=dict(title=dict(text=_m_vs(measure), side="top"), thickness=10, len=0.45, x=0.01, y=0.98,
                          xanchor="left", yanchor="top", bgcolor="rgba(252,252,251,0.9)", **RATIO_TICKS),
            name="",
        ))
    else:
        col, title, fmt = (("smoothed", "Violations per<br>inspection", ".2f") if mode == "rate"
                           else ("high_pct", "% inspections w/<br>high-severity", ".0f"))
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=ok.unit, z=ok[col], colorscale=theme.SEQUENTIAL,
            marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.85 * fade),
            customdata=np.stack([ok.name, ok.area, ok.smoothed.round(2), ok.rate.round(2), ok.ci_lo.round(2),
                                 ok.ci_hi.round(2), ok.inspections.astype(int), ok["rank"].fillna(0).astype(int),
                                 ok.high_pct.round(1), ok.flag], axis=-1),
            hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                           "Smoothed rate <b>%{customdata[2]}</b> · raw %{customdata[3]} "
                           "(95% CI %{customdata[4]}–%{customdata[5]})<br>"
                           "High-severity in %{customdata[8]}% of inspections<br>"
                           f"%{{customdata[6]:,}} inspections · rank #%{{customdata[7]}} of {len(ok)} · "
                           "%{customdata[9]}<extra></extra>"),
            colorbar=dict(title=dict(text=title, side="top"), thickness=10, len=0.45, x=0.01, y=0.98,
                          xanchor="left", yanchor="top", bgcolor="rgba(252,252,251,0.9)", tickformat=fmt),
            name="",
        ))

    if len(thin):
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=thin.unit, z=np.zeros(len(thin)), showscale=False,
            colorscale=[[0, theme.NO_DATA], [1, theme.NO_DATA]],
            marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.75),
            customdata=np.stack([thin.name, thin.inspections.astype(int)], axis=-1),
            hovertemplate=("<b>%{customdata[0]}</b><br>Only %{customdata[1]} inspections in these filters: "
                           "too few for a reliable rate<extra></extra>"),
            name="",
        ))

    if show_points in ("high", "all"):
        fac = _unit_points(level, f, selected)
        high = show_points == "high"
        if high:
            fac = _high_violation(fac)
        if len(fac):
            focused = selected is not None
            kind = "routine inspections" if f.routine_only else "inspections"
            years = f"{f.years[0]}\u2013{f.years[1]}" if f.years[1] > f.years[0] else str(f.years[0])
            if high:      # few dots: size by how far above the group average, so the worst stand out
                size = np.clip(6 + (fac.rate / fac.group_rate - HIGH_RATIO) * 4, 8, 18)
            else:
                size = np.clip(4 + np.sqrt(fac.inspections) * 1.6, 7, 16) if focused else 6
            fig.add_trace(go.Scattermap(
                lon=fac.lon, lat=fac.lat, mode="markers",
                # "Worst" dots are one strong color (size carries how bad), so the map keeps a single scale
                marker=dict(size=size, opacity=0.9 if (focused or high) else 0.65,
                            **(dict(color=FAC_SCALE[1][1]) if high else dict(
                                color=fac.rate.clip(upper=8), cmin=0, cmax=8, colorscale=FAC_SCALE,
                                colorbar=dict(title=dict(text="Facility<br>violations /<br>inspection", side="top"),
                                              thickness=10, len=0.4, x=0.99, y=0.98, xanchor="right",
                                              yanchor="top", bgcolor="rgba(252,252,251,0.9)",
                                              tickvals=[0, 2, 4, 6, 8], ticktext=["0", "2", "4", "6", "8+"])))),
                customdata=np.stack([fac.facility_id, fac.facility_name, fac.address.fillna(""), fac.category,
                                     fac.neighborhood, fac.inspections.astype(int), fac.violations.astype(int),
                                     fac.rate.round(2), fac.group_rate.round(2), fac.top_types,
                                     fac.category_group], axis=-1),
                hovertemplate=("<b>%{customdata[1]}</b><br>%{customdata[2]} \u00b7 %{customdata[4]}<br>"
                               "%{customdata[3]}<br>"
                               f"%{{customdata[5]}} {kind} ({years}) \u00b7 %{{customdata[6]}} violations<br>"
                               "<b>%{customdata[7]} per inspection</b> \u00b7 %{customdata[10]} average "
                               "%{customdata[8]}<br><br><b>Most cited</b><br>%{customdata[9]}<br><br>"
                               "<i>Click for inspection history</i><extra></extra>"),
                hoverlabel=dict(align="left"),
                name="Facilities", showlegend=False,
            ))

    if selected is not None:
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=[selected], z=[0], showscale=False, hoverinfo="skip",
            colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
            marker=dict(line=dict(color=theme.INK, width=3)), name="",
        ))

    center, zoom = _view(level, selected)
    fig.update_layout(
        map=dict(style="carto-positron", center=center, zoom=zoom),
        margin=dict(l=0, r=0, t=0, b=0), uirevision=f"{level}-{selected}", showlegend=False,
        clickmode="event",
    )
    return fig


def _unit_points(level, f, unit) -> pd.DataFrame:
    """Facility points under the filters, limited to the selected unit if there is one."""
    pts = data.facility_points(f)
    if unit is None:
        return pts
    if level == "area":
        ids = data.neighborhoods().loc[lambda h: h.area_group == unit, "neighborhood_id"]
        return pts[pts.neighborhood_id.isin(ids)]
    return pts[pts.neighborhood_id == unit]


def _high_violation(pts: pd.DataFrame) -> pd.DataFrame:
    """Facilities with enough inspections and a rate well above their facility group's, worst first."""
    ratio = pts.rate / pts.group_rate.replace(0, np.nan)
    keep = pts.inspections.ge(HIGH_MIN_INSPECTIONS) & ratio.ge(HIGH_RATIO)
    return pts[keep].assign(ratio=ratio[keep]).sort_values("ratio", ascending=False)


def _funnel_figure(r, m, selected, f):
    d = r[r.sufficient & r.inspections.gt(0)]
    if d.empty:
        return _empty_fig("No neighborhoods have enough inspections in these filters")
    n = np.geomspace(max(d.exposure.min() * 0.8, 5), d.exposure.max() * 1.25, 120)
    phi = float(r.phi.iloc[0])
    fig = go.Figure()
    for z, dash_style, label in ((data.Z998, "dot", "99.8% limit"), (data.Z95, "dash", "95% limit")):
        for sign in (1, -1):
            fig.add_trace(go.Scatter(x=n, y=np.maximum(m + sign * z * np.sqrt(phi * m / n), 0), mode="lines",
                                     line=dict(color=theme.AXIS, width=1.5, dash=dash_style), hoverinfo="skip",
                                     name=label, showlegend=sign == 1, legendgroup=label))
    fig.add_hline(y=m, line=dict(color=theme.INK_2, width=1.5),
                  annotation=dict(text=f"City {m:.2f}", font=dict(color=theme.INK_2, size=11)),
                  annotation_position="top left")
    for flag, color in (("Within range", theme.WITHIN), ("Above city", theme.ABOVE), ("Below city", theme.BELOW)):
        g = d[d.flag == flag]
        if g.empty:
            continue
        fig.add_trace(go.Scatter(
            x=g.exposure, y=g.rate, mode="markers", name=flag,
            marker=dict(size=10, color=color, line=dict(color=theme.SURFACE, width=2)),
            customdata=np.stack([g.unit, g.name, g.ci_lo.round(2), g.ci_hi.round(2), g.inspections.astype(int),
                                 g.mix_ratio.round(2)], axis=-1),
            hovertemplate=("<b>%{customdata[1]}</b><br>%{y:.2f} " + _rate_label(f)
                           + " (95% CI %{customdata[2]}–%{customdata[3]})<br>%{customdata[4]:,} inspections · "
                           "%{customdata[5]}× what its facility mix predicts<extra></extra>"),
        ))
    if selected is not None and (sel := d[d.unit == selected]).shape[0]:
        fig.add_trace(go.Scatter(
            x=sel.exposure, y=sel.rate, mode="markers+text", text=sel.name, textposition="top center",
            textfont=dict(color=theme.INK, size=12), hoverinfo="skip", showlegend=False,
            marker=dict(size=17, color="rgba(0,0,0,0)", line=dict(color=theme.HIGHLIGHT, width=3)),
        ))
    fig.update_layout(
        xaxis=dict(type="log", showgrid=False,
                   title="Mix-weighted inspections (log scale)" if f.adjust_mix else "Inspections (log scale)"),
        yaxis=dict(title=_rate_label(f).capitalize(), rangemode="tozero"),
        legend=dict(y=1.08), margin=dict(l=8, r=8, t=36, b=8), hovermode="closest",
    )
    return fig


def _intensity_figure(r, m, selected, f):
    """Inspection frequency (x) against the smoothed rate (y), one dot per unit with enough data."""
    d = r[r.sufficient & r.intensity.notna()]
    if d.empty:
        return _empty_fig("No neighborhoods have enough inspections in these filters")
    ci = float(r.city_intensity.iloc[0])
    fig = go.Figure()
    fig.add_hline(y=m, line=dict(color=theme.INK_2, width=1.5),
                  annotation=dict(text=f"City rate {m:.2f}", font=dict(color=theme.INK_2, size=11)),
                  annotation_position="top left")
    if ci == ci:
        fig.add_vline(x=ci, line=dict(color=theme.AXIS, width=1.5, dash="dash"),
                      annotation=dict(text=f"City {ci:.2f}", font=dict(color=theme.MUTED, size=11)),
                      annotation_position="bottom right")
    for flag, color in (("Within range", theme.WITHIN), ("Above city", theme.ABOVE), ("Below city", theme.BELOW)):
        g = d[d.flag == flag]
        if g.empty:
            continue
        fig.add_trace(go.Scatter(
            x=g.intensity, y=g.smoothed, mode="markers", name=flag,
            marker=dict(size=np.clip(5 + np.sqrt(g.inspections) / 3, 7, 22), color=color, opacity=0.9,
                        line=dict(color=theme.SURFACE, width=1.5)),
            customdata=np.stack([g.unit, g.name, g.inspections.astype(int), g.facility_years.astype(int)], axis=-1),
            hovertemplate=("<b>%{customdata[1]}</b><br>%{x:.2f} inspections per facility per year<br>"
                           "%{y:.2f} " + _rate_label(f) + " (smoothed)<br>"
                           "%{customdata[2]:,} inspections · %{customdata[3]:,} facility-years<extra></extra>"),
        ))
    if selected is not None and (sel := d[d.unit == selected]).shape[0]:
        fig.add_trace(go.Scatter(
            x=sel.intensity, y=sel.smoothed, mode="markers+text", text=sel.name, textposition="top center",
            textfont=dict(color=theme.INK, size=12), hoverinfo="skip", showlegend=False,
            marker=dict(size=19, color="rgba(0,0,0,0)", line=dict(color=theme.HIGHLIGHT, width=3)),
        ))
    fig.update_layout(
        xaxis=dict(title=("Routine inspections" if f.routine_only else "Inspections") + " per facility per year",
                   showgrid=False, zeroline=False),
        yaxis=dict(title=_rate_label(f).capitalize() + ", smoothed", rangemode="tozero"),
        legend=dict(y=1.08), margin=dict(l=8, r=8, t=36, b=8), hovermode="closest",
    )
    return fig


def _heatmap_figure(level, r, cats, selected, measure="share"):
    ok = r[r.sufficient].copy()
    if ok.empty or cats.empty:
        return _empty_fig("Not enough data in these filters", 320)
    note = ""
    if level == "neighborhood" and len(ok) > 40:
        ok = ok.nlargest(40, "inspections")
        note = ("Showing the 40 neighborhoods with the most inspections; significance is corrected across all "
                f"{int(r.sufficient.sum())} rated neighborhoods")
    ok = ok.sort_values("smoothed", ascending=True)              # highest rate at the top
    order = cats.groupby("violation_category").c.sum().sort_values(ascending=False).index.tolist()
    c = cats[cats.unit.isin(ok.unit)]
    piv = lambda col: c.pivot(index="unit", columns="violation_category", values=col).reindex(index=ok.unit, columns=order)
    ratio, q, cnt, val, city = piv("ratio"), piv("q"), piv("c"), piv("value"), piv("city_value")
    sig = piv("sig").eq(True)
    color = _log_ratio(ratio).where(sig, 0)
    names = ok.name.tolist()
    fmt = np.vectorize(lambda v: _m_fmt(v, measure), otypes=[object])
    custom = np.dstack([
        np.tile(np.array(order, dtype=object), (len(names), 1)),
        cnt.fillna(0).astype(int).to_numpy(), fmt(val.to_numpy(float)), fmt(city.to_numpy(float)),
        np.vectorize(lambda v: _fmt(v, ".2f"), otypes=[object])(ratio.to_numpy(float)),
        np.vectorize(_sig_word, otypes=[object])(q.to_numpy(float)),
    ])
    fig = go.Figure(go.Heatmap(
        z=color.to_numpy(), x=[_short(o, 22) for o in order], y=names, zmin=-LQ_CLIP, zmax=LQ_CLIP,
        colorscale=theme.DIVERGING, xgap=2, ygap=2, customdata=custom,
        colorbar=dict(title=dict(text=_m_vs(measure), side="top"), thickness=10, len=0.5, **RATIO_TICKS),
        hovertemplate=("<b>%{y}</b> · %{customdata[0]}<br>%{customdata[2]} here vs %{customdata[3]} city-wide<br>"
                       f"{_m_ratio_word(measure)} %{{customdata[4]}} (%{{customdata[5]}})<br>"
                       "%{customdata[1]:,} citations<extra></extra>"),
    ))
    if selected is not None and selected in ok.unit.values:
        i = ok.unit.tolist().index(selected)
        fig.add_shape(type="rect", xref="paper", x0=0, x1=1, y0=i - 0.5, y1=i + 0.5,
                      line=dict(color=theme.HIGHLIGHT, width=2.5))
    fig.update_layout(
        height=max(320, 22 * len(names) + 210),
        xaxis=dict(side="top", tickangle=-45, showgrid=False, fixedrange=True, automargin=True),
        yaxis=dict(showgrid=False, fixedrange=True, automargin=True),
        margin=dict(l=8, r=8, t=150, b=30 if note else 8),
    )
    if note:
        fig.add_annotation(text=note, x=0, y=-0.02, xref="paper", yref="paper", yanchor="top", xanchor="left",
                           showarrow=False, font=dict(color=theme.MUTED, size=11))
    return fig


def _moran_figure(cm: pd.DataFrame):
    if cm.empty or cm.moran_i.isna().all():
        return _empty_fig("Not enough neighborhoods with data to test clustering", 300)
    d = cm.dropna(subset=["moran_i"]).sort_values("moran_i")
    sig = d.sig.to_numpy(bool)
    dispersed = (d.q.lt(data.FDR_ALPHA) & d.moran_i.lt(0)).to_numpy(bool)
    verdict = np.select([sig, dispersed], ["clusters", "significantly dispersed"],
                        "no evidence of clustering after FDR correction")
    fig = go.Figure(go.Bar(
        x=d.moran_i, y=[_short(c, 34) for c in d.violation_category], orientation="h",
        marker=dict(color=np.select([sig, dispersed], [theme.SERIES[0], theme.BLUE[250]], theme.WITHIN),
                    line=dict(color=theme.SURFACE, width=1)),
        customdata=np.stack([d.violation_category, [_fmt(v, ".4f") for v in d.p], [_fmt(v, ".3f") for v in d.q],
                             d.citations, verdict], axis=-1),
        hovertemplate=("<b>%{customdata[0]}</b><br>Moran's I = %{x:.2f} · p = %{customdata[1]} · "
                       "FDR q = %{customdata[2]}<br>%{customdata[4]}<br>"
                       "%{customdata[3]:,} citations<extra></extra>"),
    ))
    fig.add_vline(x=0, line=dict(color=theme.AXIS, width=1.5))
    fig.update_layout(height=60 + 19 * len(d), xaxis=dict(title="Clustering strength", zeroline=False),
                      yaxis=dict(showgrid=False, fixedrange=True), margin=dict(l=8, r=8, t=8, b=8), bargap=0.3)
    return fig


def _cluster_note(cm, gi, gp, lisa_rate, level, measure="share"):
    word = "areas" if level == "area" else "neighborhoods"
    kids = []
    if gi == gi:
        verdict = "do cluster" if gp < 0.05 else "do not significantly cluster"
        kids += ["Overall violation rates ", html.B(verdict), f" across {word} (Moran's I = {gi:.2f}, p = {gp:.3f}). "]
    hot = lisa_rate[lisa_rate.lisa_class == "Hot spot"]
    flagged = lisa_rate[lisa_rate.lisa_class != "Not significant"]
    if len(hot):
        names = data.units(level).set_index("unit").loc[hot.unit, "name"].tolist()
        kids += ["Local hot spot (", FDR_NOTE, "): ",
                 html.B(", ".join(names[:8]) + ("\u2026" if len(names) > 8 else "")), ". "]
    elif len(lisa_rate):
        n, raw = len(flagged), int((lisa_rate.lisa_p < 0.05).sum())
        kids += ["No local hot spot of the overall rate. " if n == 0 else "",
                 f"{n} local rate {'cluster survives' if n == 1 else 'clusters survive'} false-discovery correction",
                 f" ({raw} at an uncorrected p < 0.05). " if raw else ". "]
    sig = cm[cm.sig]
    how = "their share of violations" if measure == "share" else "citations per inspection"
    if len(sig):
        kids += [html.B(f"{len(sig)} of {len(cm)}"), f" violation types cluster on {how} ({FDR_NOTE}); strongest: ",
                 html.B(", ".join(sig.violation_category.head(3))), "."]
    elif len(cm):
        kids += [f"No violation type clusters on {how} after false-discovery correction."]
    return kids


# ---------------------------------------------------------------------------
# Answers (one plain-language paragraph per sub-question, from the current filters)
# ---------------------------------------------------------------------------
def _differ(r: pd.DataFrame) -> pd.DataFrame:
    return r[r.sufficient & r.flag.isin(["Above city", "Below city"])]


def _answer_rates(level, f, r, m):
    word = "areas" if level == "area" else "neighborhoods"
    ok = r[r.sufficient]
    if len(ok) < 2:
        return f"Too few {word} have {data.MIN_INSPECTIONS}+ inspections in these filters. Widen the years or groups."
    hi, lo = ok.loc[ok.smoothed.idxmax()], ok.loc[ok.smoothed.idxmin()]
    raw, _ = data.unit_rates(level, dataclasses.replace(f, adjust_mix=False))
    adj, _ = data.unit_rates(level, dataclasses.replace(f, adjust_mix=True))
    d_raw, d_adj = _differ(raw), _differ(adj)
    keyed = d_adj.set_index("unit").flag
    lost = d_raw[d_raw.unit.map(keyed).ne(d_raw.flag)]
    gained = d_adj[~d_adj.unit.isin(d_raw.unit)]
    rated = int(raw.sufficient.sum())
    shown = "mix-adjusted " if f.adjust_mix else ""
    kids = [f"The city averages ", html.B(f"{m:.2f} {_rate_label(f)}"), f". Smoothed {shown}rates run from ",
            html.B(f"{lo.smoothed:.2f} in {lo['name']}"), " to ", html.B(f"{hi.smoothed:.2f} in {hi['name']}"),
            f" ({hi.smoothed / lo.smoothed:.1f}\u00d7)" if lo.smoothed else "", ", and ",
            html.B(f"{len(_differ(r))} of {len(ok)}"), f" {word} sit outside the 95% funnel limits, where about "
            f"{0.05 * len(ok):.0f} would by chance. The differences are real, not noise. "]
    rho, p, n = data.intensity_vs_rate(level, f)
    if rho == rho:
        verdict = ("is unrelated to the rate" if p >= 0.05 else
                   "goes with higher rates" if rho > 0 else "goes with lower rates")
        lo_i, hi_i = ok.intensity.min(), ok.intensity.max()
        kids += [html.B("Inspection frequency does not drive them" if p >= 0.05 else
                        "Inspection frequency is related"),
                 f": every rate is per {'routine ' if f.routine_only else ''}inspection, so extra visits do not add "
                 f"violations by themselves, and frequency ({lo_i:.2f}\u2013{hi_i:.2f} inspections per facility per "
                 f"year) {verdict} (Spearman \u03c1 = {rho:.2f}, p = {p:.2f}, {n} {word}). "]
    kids += [html.B("Facility mix explains part"), f": compared with what their own mix of facility types would "
             f"score at city rates, {len(d_adj)} of {rated} still differ."]
    if len(lost):
        kids += [f" {len(lost)} lose or change their flag, including {_names(lost)}"
                 + (f", while {len(gained)} gain one" if len(gained) else "") + "."]
    if not f.adjust_mix:
        kids += [" Turn on ", html.B("Facility mix: Adjust rates"), " to map the adjusted version."]
    return kids


def _answer_cluster(level, f, cats, cm, gi, gp, lisa_rate, measure):
    word = "areas" if level == "area" else "neighborhoods"
    kids = _cluster_note(cm, gi, gp, lisa_rate, level, measure)
    over = cats[cats.sig & (cats.z > 0)]
    if len(cats):
        rated = cats.loc[cats.sufficient, "unit"].nunique()
        kids += [f" In the mix heatmap, ", html.B(f"{over.unit.nunique()} of {rated}"),
                 f" {word} have at least one type that is significantly over-represented."]
    if measure == "share":
        kids += [" Shares do not depend on how often a place is inspected, so this is the frequency-free view; "
                 "switch ", html.B("Violation types as: Per inspection"), " for citations per visit."]
    return kids


def _answer_compare(f, measure):
    try:
        r, _ = data.unit_rates("area", dataclasses.replace(f, adjust_mix=False))
        adj, _ = data.unit_rates("area", dataclasses.replace(f, adjust_mix=True))
        cats = data.unit_categories("area", f, measure)
    except DataUnavailable as e:
        return str(e)
    r, adj = r.set_index("unit"), adj.set_index("unit")
    if not {"Downtown", "Oakland"} <= set(r.index[r.sufficient]):
        return "Downtown or Oakland has too few inspections in these filters to compare."
    dt, oak = r.loc["Downtown"], r.loc["Oakland"]
    word = lambda fl: {"Above city": "above the city", "Below city": "below the city"}.get(fl, "within range of the city")
    hi_name, hi, lo = ("Oakland", oak, dt) if oak.smoothed >= dt.smoothed else ("Downtown", dt, oak)
    kids = [html.B(f"{hi_name} has the higher rate"), f": {hi.smoothed:.2f} vs {lo.smoothed:.2f} {_rate_label(dataclasses.replace(f, adjust_mix=False))} "
            f"(smoothed; Oakland {word(oak.flag)}, Downtown {word(dt.flag)}). ",
            html.B("After facility mix"), f", Oakland is {oak.mix_ratio:.2f}\u00d7 what its facilities predict "
            f"({word(adj.loc['Oakland', 'flag'])}) and Downtown {dt.mix_ratio:.2f}\u00d7 "
            f"({word(adj.loc['Downtown', 'flag'])}). "]
    for name in ("Oakland", "Downtown"):
        top = cats[(cats.unit == name) & cats.sig & (cats.z > 0)].nlargest(3, "ratio")
        if len(top):
            ratio = "LQ" if measure == "share" else "rate ratio"
            kids += [f"{name} over-represents ",
                     html.B(", ".join(f"{t.violation_category} ({ratio} {t.ratio:.2f})" for t in top.itertuples())),
                     ". "]
        else:
            kids += [f"No violation type is significantly over-represented in {name}. "]
    kids += ["Use the ", html.B("Downtown vs. Oakland"), " button below for every type side by side."]
    return kids


# Headlines: the one-sentence answer and key figures shown above each "How we know" paragraph.
def _head_rates(level, f, r, m):
    word = "areas" if level == "area" else "neighborhoods"
    ok = r[r.sufficient]
    if len(ok) < 2:
        return f"Too few {word} have enough inspections in these filters.", []
    hi, lo = ok.loc[ok.smoothed.idxmax()], ok.loc[ok.smoothed.idxmin()]
    n_diff = len(_differ(r))
    lead = (f"Yes. Rates differ a lot between {word}" if n_diff > 0.15 * len(ok) else
            f"Only a little. Most {word} sit close to the city average" if n_diff else
            f"No. No {word[:-1]} differs from the city average by more than chance")
    rho, p, _ = data.intensity_vs_rate(level, f)
    tail = ("." if rho != rho else
            ", and it isn't because some get inspected more often." if p >= 0.05 else
            f", and more often inspected {word} have {'higher' if rho > 0 else 'lower'} rates.")
    figs = [(f"{hi.smoothed / lo.smoothed:.1f}×" if lo.smoothed else "–",
             f"{hi['name']} ({hi.smoothed:.1f}) vs. {lo['name']} ({lo.smoothed:.1f})"),
            (f"{n_diff} of {len(ok)}", f"{word} differ from the city by more than chance")]
    return [html.B(lead + tail)], _figs(*figs)


def _head_cluster(level, cats, cm, measure):
    word = "areas" if level == "area" else "neighborhoods"
    if cm.empty:
        return "Not enough data to test clustering in these filters.", []
    sig = cm[cm.sig]
    if sig.empty:
        return [html.B("No. No violation type clusters in one part of the city more than chance would.")], []
    top = sig.violation_category.head(2).tolist()
    lead = (f"Yes, for some types. {' and '.join(top)} "
            f"{'bunch' if len(top) > 1 else 'bunches'} up in particular parts of the city.")
    over = cats[cats.sig & (cats.z > 0)].unit.nunique() if len(cats) else 0
    rated = cats.loc[cats.sufficient, "unit"].nunique() if len(cats) else 0
    return [html.B(lead)], _figs((f"{len(sig)} of {len(cm)}", "violation types cluster"),
                                 (f"{over} of {rated}", f"{word} stand out for at least one type"))


def _head_compare(f, measure):
    try:
        r, _ = data.unit_rates("area", dataclasses.replace(f, adjust_mix=False))
    except DataUnavailable as e:
        return str(e), []
    r = r.set_index("unit")
    if not {"Downtown", "Oakland"} <= set(r.index[r.sufficient]):
        return "Downtown or Oakland has too few inspections in these filters to compare.", []
    dt, oak = r.loc["Downtown"], r.loc["Oakland"]
    (hi_name, hi), (lo_name, lo) = sorted([("Oakland", oak), ("Downtown", dt)], key=lambda x: -x[1].smoothed)
    gap = (hi.smoothed / lo.smoothed - 1) * 100 if lo.smoothed else 0
    mix = ("and still higher once each area's mix of restaurants is accounted for" if hi.mix_ratio > lo.mix_ratio
           else "but that is explained by its mix of restaurants")
    lead = f"{hi_name} runs {gap:.0f}% higher, {mix}."
    figs = [(f"{oak.smoothed:.2f}", "Oakland, violations per inspection"),
            (f"{dt.smoothed:.2f}", "Downtown, violations per inspection")]
    return [html.B(lead)], _figs(*figs)


def _dumbbell(cats_unit: pd.DataFrame, unit_word: str, measure="share", dark=None):
    if cats_unit.empty or not cats_unit.sufficient.any():
        return html.Div(f"Too few inspections to test violation types in this {unit_word}.", className="hint")
    sig = cats_unit[cats_unit.sig]
    top = pd.concat([sig[sig.z > 0].nlargest(5, "z"), sig[sig.z < 0].nsmallest(2, "z")])
    if top.empty:
        what = "the city mix" if measure == "share" else "the city rate"
        return html.Div(f"No violation type differs significantly from {what} ({FDR_NOTE}).", className="hint")
    top = top.sort_values("ratio")
    fig = go.Figure()
    for _, row in top.iterrows():
        fig.add_trace(go.Scatter(x=[row.city_value * 100, row.value * 100], y=[_short(row.violation_category, 30)] * 2,
                                 mode="lines", line=dict(color=theme.AXIS, width=2), hoverinfo="skip", showlegend=False))
    y = [_short(c, 30) for c in top.violation_category]
    suffix = _m_unit(measure)
    fig.add_trace(go.Scatter(x=top.city_value * 100, y=y, mode="markers", name="City",
                             marker=dict(size=10, color=theme.MUTED, line=dict(color=theme.SURFACE, width=2)),
                             hovertemplate="City-wide: %{x:.1f}" + suffix + "<extra></extra>"))
    fig.add_trace(go.Scatter(x=top.value * 100, y=y, mode="markers", name=f"This {unit_word}",
                             marker=dict(size=11, color=theme.SERIES[0], line=dict(color=theme.SURFACE, width=2)),
                             customdata=np.stack([top.ratio.round(2), top.c, [_fmt(v, ".3g") for v in top.q]], axis=-1),
                             hovertemplate=("This " + unit_word + ": %{x:.1f}" + suffix + " ("
                                            + ("LQ" if measure == "share" else "rate ratio")
                                            + " %{customdata[0]}, q = %{customdata[2]}, "
                                            "%{customdata[1]:,} citations)<extra></extra>")))
    fig.update_layout(height=40 + 30 * len(top), margin=dict(l=4, r=8, t=28, b=4),
                      xaxis=dict(title=None, ticksuffix="%" if measure == "share" else "", rangemode="tozero"),
                      yaxis=dict(showgrid=False), legend=dict(y=1.0, yanchor="bottom"))
    return dcc.Graph(figure=theme.themed(fig, dark), config={**theme.GRAPH_CONFIG, "displayModeBar": False})


def _trend(level, f, unit, unit_word, dark=None):
    t = data.unit_trend(level, f, unit)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=t.year, y=t.city, mode="lines", name="City", line=dict(color=theme.MUTED, width=2, dash="dash"),
                             hovertemplate="%{x}: city %{y:.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=t.year, y=t.unit, mode="lines+markers", name=f"This {unit_word}",
                             line=dict(color=theme.SERIES[0], width=2), marker=dict(size=8),
                             customdata=t.unit_n.fillna(0), connectgaps=False,
                             hovertemplate="%{x}: %{y:.2f} (%{customdata:,} inspections)<extra></extra>"))
    lo, hi = f.years
    fig.add_vrect(x0=lo - 0.5, x1=hi + 0.5, fillcolor="#e6effb", opacity=0.45, line_width=0, layer="below")
    fig.update_layout(height=190, margin=dict(l=4, r=8, t=28, b=4), hovermode="x unified",
                      xaxis=dict(dtick=2, showgrid=False), yaxis=dict(rangemode="tozero"),
                      legend=dict(y=1.0, yanchor="bottom"))
    return dcc.Graph(figure=theme.themed(fig, dark), config={**theme.GRAPH_CONFIG, "displayModeBar": False})


def _profile(level, f, r, m, cats, selected, dark=None, lisa_class=None, measure="share"):
    unit_word = "area" if level == "area" else "neighborhood"
    city_int = float(r.city_intensity.iloc[0]) if len(r) else np.nan
    if selected is None or selected not in set(r.unit):
        return [
            html.Div("Citywide", className="profile-kicker"),
            html.Div("City of Pittsburgh", className="profile-name"),
            html.Div([html.Span(f"{m:.2f}", className="bignum"), html.Span(_rate_label(f), className="bignum-unit")]),
            *_top_facilities(level, f, None),
            html.P(f"Select a {unit_word} on the map to see how it compares.", className="hint",
                   style={"marginTop": "12px"}),
        ]

    row = r[r.unit == selected].iloc[0]
    kids = [html.Div(unit_word.title(), className="profile-kicker"),
            html.Div(row["name"], className="profile-name"),
            html.Div(row.area if level == "neighborhood" else "Area group", className="profile-area")]
    chips = [_flag_chip(row.flag)]
    if row.sufficient:
        chips.append(html.Span(f"Rank {int(row['rank'])} of {int(r.sufficient.sum())}", className="chip chip-none"))
    if lisa_class in ("Hot spot", "Cold spot", "High among low", "Low among high"):
        warm = lisa_class.startswith(("Hot", "High"))
        chips.append(html.Span(lisa_class, className="chip " + ("chip-above" if warm else "chip-below"),
                               title=f"Local Moran's I on the violation rate, {FDR_NOTE}"))
    kids.append(html.Div(chips, className="chips"))

    if row.inspections == 0:
        kids.append(html.Div("No inspections of city-assigned facilities match these filters.", className="hint"))
        return kids

    diff = (row.smoothed / m - 1) * 100 if m else 0
    sign = "+" if diff >= 0 else "\u2212"
    kids += [
        html.Div([html.Span(f"{row.smoothed:.2f}", className="bignum"),
                  html.Span(_rate_label(f), className="bignum-unit")]),
        html.Div(f"{sign}{abs(diff):.0f}% vs. the city average ({m:.2f})", className="compare-line",
                 title=f"Smoothed rate. Raw {row.rate:.2f}, 95% CI {row.ci_lo:.2f}\u2013{row.ci_hi:.2f}"),
        html.Div(className="mini-stats mini-stats-3", children=[
            stat("Inspections", fmt_int(row.inspections)),
            stat("Per facility", _fmt(row.intensity, ".2f"), f"a year \u00b7 city {_fmt(city_int, '.2f')}"),
            stat("High-severity", f"{row.high_pct:.0f}%", "of inspections"),
        ]),
    ]
    if not row.sufficient:
        kids.append(html.Div(f"Fewer than {data.MIN_INSPECTIONS} inspections: treat these numbers as indicative only.",
                             className="hint"))
    kids += [html.Div("Violation types that stand out", className="subhead",
                      title=f"Compared with the city; only differences beyond chance ({FDR_NOTE})"),
             _dumbbell(cats[cats.unit == selected], unit_word, measure, dark),
             html.Div("Trend", className="subhead",
                      title="Shaded band: the selected years" + ("; not mix-adjusted" if f.adjust_mix else "")),
             _trend(level, f, selected, unit_word, dark),
             *_top_facilities(level, f, selected)]
    return kids


def _top_facilities(level, f, unit, k: int = 5):
    """The k facilities furthest above their group's rate (in the unit, or citywide), as links to their card."""
    top = _high_violation(_unit_points(level, f, unit)).head(k)
    where = "here" if unit is not None else "citywide"
    head = [html.Div(f"Worst restaurants {where}", className="subhead",
                     title=f"{HIGH_MIN_INSPECTIONS}+ inspections, ranked by violations per inspection compared with "
                           "the average for their type of facility"),
            html.Div("Violations per inspection · times their type's average", className="hint")]
    if top.empty:
        return head + [html.Div(f"None at {HIGH_RATIO:g}× their group average in these filters.",
                                className="hint")]
    rows = [html.Button(
        id={"type": "q3-fac-link", "index": int(x.facility_id)}, n_clicks=0, className="fac-link",
        title=f"{x.category_group} average {x.group_rate:.2f} per inspection",
        children=[html.Span([html.Span(x.facility_name, className="fac-link-name"),
                             html.Span(f"{x.neighborhood} · {fmt_int(x.inspections)} inspections",
                                       className="fac-link-meta")], className="fac-link-text"),
                  html.Span([html.B(f"{x.rate:.1f}"), f" · {x.ratio:.1f}×"], className="fac-link-rate")])
        for x in top.itertuples()]
    return head + [html.Div(rows, className="fac-links")]


# ---------------------------------------------------------------------------
# Facility card (opened by clicking a facility dot on the map)
# ---------------------------------------------------------------------------
ENFORCEMENT = ("Consumer Alert", "Ordered To Close", "Closure/Imminent Hazard", "Closure/No Entry",
               "Closure/Unpaid Fees", "Inspected/Permit denied")
DAY_MS = 86_400_000


def _facility_history(insp, viol, f, dark):
    """One stacked bar per inspection in the selected years (all purposes; non-routine ones faded)."""
    if insp.empty:
        return html.Div("No inspections in the selected years.", className="hint")
    types = (viol[viol.severity.isin(f.severities)].groupby("inspection_id").violation_category
             .agg(lambda x: "<br>".join(f"\u2022 {c}" for c in sorted(set(x))[:8])))
    text = insp.inspection_id.map(types).fillna("No violations cited")
    routine = insp.purpose_group.eq("Routine").to_numpy()
    span = (insp.inspection_date.max() - insp.inspection_date.min()).days
    width = DAY_MS * max(5, min(40, span / 90))      # narrow enough that visits weeks apart don't overlap
    total = insp[[f"n_{x}" for x in f.severities]].sum(axis=1)
    custom = np.stack([insp.purpose, insp.placard.fillna(""), text, total], axis=-1)
    fig = go.Figure()
    for sev in theme.SEVERITIES:
        if sev not in f.severities:
            continue
        fig.add_trace(go.Bar(
            x=insp.inspection_date, y=insp[f"n_{sev}"], name=sev.title(), width=width,
            marker=dict(color=theme.SEVERITY_COLORS[sev], opacity=np.where(routine, 1.0, 0.45),
                        line=dict(color=theme.SURFACE, width=1)),
            customdata=custom, hoverlabel=dict(align="left"),
            hovertemplate=("<b>%{x|%b %d, %Y}</b> \u00b7 %{customdata[0]}<br>%{customdata[1]}<br>"
                           "%{customdata[3]} violations (" + sev + ": %{y})<br>%{customdata[2]}<extra></extra>"),
        ))
    enf = insp[insp.placard.isin(ENFORCEMENT)]
    if len(enf):
        fig.add_trace(go.Scatter(
            x=enf.inspection_date, y=total[enf.index] + 0.6, mode="markers", name="Enforcement",
            marker=dict(symbol="triangle-down", size=11, color=theme.ABOVE, line=dict(color=theme.SURFACE, width=1.5)),
            customdata=enf.placard, hovertemplate="%{x|%b %d, %Y}: <b>%{customdata}</b><extra></extra>",
        ))
    fig.update_layout(barmode="stack", height=260, margin=dict(l=4, r=8, t=28, b=4), bargap=0,
                      hovermode="closest", legend=dict(y=1.0, yanchor="bottom", orientation="h"),
                      xaxis=dict(showgrid=False, type="date"),
                      yaxis=dict(title="Violations", rangemode="tozero", dtick=None))
    return dcc.Graph(figure=theme.themed(fig, dark), config={**theme.GRAPH_CONFIG, "displayModeBar": False})


def _facility_types(insp, viol, f, dark):
    """Violation types cited at this facility (filtered inspections and severities), stacked by severity."""
    v = viol[viol.inspection_id.isin(insp.inspection_id) & viol.severity.isin(f.severities)]
    if v.empty:
        return html.Div("No violations cited in these filters.", className="hint")
    t = v.pivot_table(index="violation_category", columns="severity", values="is_repeat", aggfunc="size",
                      fill_value=0)
    t["total"] = t.sum(axis=1)
    visits = v.groupby("violation_category").inspection_id.nunique()
    t = t.nlargest(12, "total").sort_values("total")
    y = [_short(c, 30) for c in t.index]
    n = len(insp)
    fig = go.Figure()
    for sev in theme.SEVERITIES:
        if sev not in t:
            continue
        fig.add_trace(go.Bar(
            y=y, x=t[sev], orientation="h", name=sev.title(),
            marker=dict(color=theme.SEVERITY_COLORS[sev], line=dict(color=theme.SURFACE, width=1)),
            customdata=np.stack([t.index, visits.reindex(t.index).fillna(0).astype(int), t.total], axis=-1),
            hovertemplate=("<b>%{customdata[0]}</b><br>" + sev.title() + ": %{x}<br>Cited at %{customdata[1]} of "
                           f"{n} inspections \u00b7 %{{customdata[2]}} citations in all<extra></extra>"),
        ))
    fig.update_layout(barmode="stack", height=60 + 24 * len(t), margin=dict(l=4, r=8, t=28, b=4), bargap=0.3,
                      legend=dict(y=1.0, yanchor="bottom", orientation="h"),
                      xaxis=dict(title=None, dtick=1 if t.total.max() <= 8 else None), yaxis=dict(showgrid=False))
    return dcc.Graph(figure=theme.themed(fig, dark), config={**theme.GRAPH_CONFIG, "displayModeBar": False})


def _facility_card(fid, f, dark):
    meta = data.facilities().set_index("facility_id")
    if fid not in meta.index:
        return [], html.Div("That facility is not in the city data.", className="hint")
    row = meta.loc[fid]
    insp, viol = data.facility_detail(fid)
    insp = insp[insp.year.between(*f.years)]
    hood = data.neighborhoods().set_index("neighborhood_id").neighborhood.get(row.neighborhood_id, "")
    head = [html.Div("Facility", className="profile-kicker"),
            html.Div(row.facility_name, className="profile-name"),
            html.Div(" \u00b7 ".join(x for x in (row.address, hood, row.category) if isinstance(x, str) and x),
                     className="profile-area")]
    scope = insp[insp.purpose_group.eq("Routine")] if f.routine_only else insp
    kind = "routine inspections" if f.routine_only else "inspections"
    yrs = f"{f.years[0]}\u2013{f.years[1]}" if f.years[1] > f.years[0] else str(f.years[0])
    if scope.empty:
        return head, html.Div(f"No {kind} in {yrs}.", className="hint")
    v = scope[[f"n_{x}" for x in f.severities]].sum().sum()
    rate = v / len(scope)
    pts = data.facility_points(f)
    grp = pts.loc[pts.category_group == row.category_group, ["violations", "inspections"]].sum()
    grp_rate = grp.violations / grp.inspections if grp.inspections else np.nan
    v_scope = viol[viol.inspection_id.isin(scope.inspection_id) & viol.severity.isin(f.severities)]
    enf = insp[insp.placard.isin(ENFORCEMENT)]
    chip = ("chip-above" if rate > grp_rate * 1.25 else "chip-below" if rate < grp_rate * 0.75 else "chip-within")
    head.append(html.Div(className="chips", children=[
        html.Span(f"{rate / grp_rate:.1f}\u00d7 the {row.category_group} average" if grp_rate == grp_rate and grp_rate
                  else row.category_group, className=f"chip {chip}",
                  title=f"{_fmt(grp_rate, '.2f')} violations per inspection across {row.category_group} facilities "
                        "in these filters"),
        *([html.Span(f"{len(enf)} enforcement action{'s' if len(enf) != 1 else ''}", className="chip chip-above")]
          if len(enf) else [])]))
    body = [
        html.Div(className="stat-strip fac-stats", children=[
            stat(kind.capitalize(), fmt_int(len(scope)), yrs),
            stat("Violations", fmt_int(v), f"{rate:.2f} per inspection"),
            stat("Group average", _fmt(grp_rate, ".2f"), f"{row.category_group}, per inspection"),
            stat("High-severity", fmt_int(scope.n_high.sum()) if "high" in f.severities else "\u2013",
                 "citations"),
            stat("Repeat citations", fmt_int(int(v_scope.is_repeat.sum())), "same type as last visit"),
            stat("Last inspection", insp.inspection_date.max().strftime("%b %d, %Y"), "any purpose"),
        ]),
        html.Div(className="grid grid-2", children=[
            html.Div([html.Div("Inspection history", className="subhead"),
                      html.Div(f"Every inspection {yrs}, stacked by severity. Faded bars are follow-up, complaint and "
                               "other non-routine visits; red markers are enforcement actions.", className="hint"),
                      _facility_history(insp, viol, f, dark)]),
            html.Div([html.Div("Violation types cited", className="subhead"),
                      html.Div(f"Across its {fmt_int(len(scope))} {kind}, {yrs}.", className="hint"),
                      _facility_types(scope, viol, f, dark)]),
        ]),
    ]
    return head, body


def _table(level, r, f):
    d = r.sort_values(["rank", "inspections"], ascending=[True, False], na_position="last").copy()
    d["ci"] = np.where(d.inspections > 0, d.ci_lo.round(2).astype(str) + "–" + d.ci_hi.round(2).astype(str), "")
    cols = [{"name": "#", "id": "rank", "type": "numeric"},
            {"name": "Area" if level == "area" else "Neighborhood", "id": "name"}]
    if level == "neighborhood":
        cols.append({"name": "Area", "id": "area"})
    cols += [{"name": "Inspections", "id": "inspections", "type": "numeric", "format": {"specifier": ","}},
             {"name": "Insp. per facility-yr", "id": "intensity", "type": "numeric", "format": {"specifier": ".2f"}},
             {"name": "Rate", "id": "smoothed", "type": "numeric", "format": {"specifier": ".2f"}},
             {"name": "95% CI", "id": "ci"},
             {"name": "High sev. %", "id": "high_pct", "type": "numeric", "format": {"specifier": ".0f"}},
             {"name": "Vs. city", "id": "flag"}]
    out = d[["unit", "rank", "name", "area", "inspections", "intensity", "smoothed", "rate", "ci", "high_pct",
             "flag"]]
    out = out.replace({np.nan: None})
    return out.to_dict("records"), cols


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------
@callback(
    Output("q3-level", "value"), Output("q3-compare", "value"), Output("q3-compare", "options"),
    Input("q3-level", "value"), Input("q3-quick", "n_clicks"),
)
def _level_controls(level, _quick):
    comp = []
    if ctx.triggered_id == "q3-quick":
        level, comp = "area", ["Downtown", "Oakland"]
    u = data.units(level).sort_values("name")
    compare = [{"label": n, "value": k} for k, n in zip(u.unit, u.name)]
    return level, comp, compare


# One search box for places and restaurants. Option values are tagged strings: "u:<unit>" selects a
# neighborhood or area, "f:<facility_id>" opens a facility card.
def _unit_value(unit) -> str | None:
    return None if unit is None else f"u:{unit}"


def _parse_unit(value, level):
    if not isinstance(value, str) or not value.startswith("u:"):
        return None
    raw = value[2:]
    return int(raw) if level == "neighborhood" and raw.isdigit() else raw


def _parse_facility(value):
    if isinstance(value, str) and value.startswith("f:") and value[2:].isdigit():
        return int(value[2:])
    return None


@callback(Output("q3-search", "options"), Input("q3-search", "search_value"), Input("q3-level", "value"),
          State("q3-search", "value"))
def _search_options(text, level, value):
    """Places match on name or area; restaurants on name or address (matched here, since thousands of
    facilities are too many to send to the browser)."""
    try:
        u = data.units(level).sort_values("name")
        fac = data.facilities()
    except DataUnavailable:
        return []
    kind = "Area" if level == "area" else "Neighborhood"
    t = (text or "").strip().lower()
    hay = u.name.str.lower() + " " + u.area.fillna("").str.lower()
    places = u if not t else u[hay.str.contains(t, regex=False)]
    opts = [{"label": f"{n}  ·  {kind}", "value": _unit_value(k)} for k, n in zip(places.unit, places.name)]
    if len(t) >= 2:
        hoods = data.neighborhoods().set_index("neighborhood_id").neighborhood
        name = fac.facility_name.fillna("").str.lower()
        addr = fac.address.fillna("").str.lower()
        hit = fac[name.str.contains(t, regex=False) | addr.str.contains(t, regex=False)]
        hit = hit.assign(_later=~name[hit.index].str.startswith(t)).sort_values(["_later", "facility_name"])
        opts += [{"label": f"{x.facility_name}  ·  {x.address or ''}, {hoods.get(x.neighborhood_id, '')}",
                  "value": f"f:{int(x.facility_id)}"} for x in hit.head(FAC_SEARCH_LIMIT).itertuples()]
    if value and not any(o["value"] == value for o in opts):     # keep the current choice displayable
        if (fid := _parse_facility(value)) is not None:
            opts += [{"label": x.facility_name, "value": value} for x in fac[fac.facility_id == fid].itertuples()]
        elif (unit := _parse_unit(value, level)) is not None:
            opts += [{"label": f"{x.name}  ·  {kind}", "value": value} for x in u[u.unit == unit].itertuples()]
    return opts


@callback(Output("q3-category-wrap", "style"), Output("q3-hotvar-wrap", "style"), Input("q3-mode", "value"))
def _toggle_dropdowns(mode):
    show, hide = {}, {"display": "none"}
    return (show if mode == "category" else hide), (show if mode == "hotspots" else hide)




# ---------------------------------------------------------------------------
# Year playback. Every year's values are computed once when Play is pressed and
# sent to the browser, which then only recolors the map (Plotly.restyle with a
# short blend between years). Nothing else on the page re-renders, the map is not
# reloaded, and the color scale is fixed across years so they can be compared.
# ---------------------------------------------------------------------------
LISA_INDEX = {"Cold spot": 0, "Low among high": 1, "Not significant": 2, "High among low": 3, "Hot spot": 4}


def _fmt(v, spec):
    return "\u2013" if v is None or v != v else format(v, spec)


def _playback(level, f, mode, category, hotvar, selected, dark, measure="share"):
    lo, hi = f.years if f.years[1] > f.years[0] else data.year_bounds()
    u = data.units(level).set_index("unit")
    locs = u.index.tolist()
    frames = []
    for y in range(lo, hi + 1):
        fy = dataclasses.replace(f, years=(y, y))
        r, m = data.unit_rates(level, fy)
        r = r.set_index("unit").reindex(locs)
        ok = r.sufficient.eq(True)
        n = r.inspections.fillna(0).astype(int)
        if mode == "category":
            cats = data.unit_categories(level, fy, measure)
            c = cats[cats.violation_category == category].set_index("unit").reindex(locs)
            val = _log_ratio(c.ratio)
            city = float(c.city_value.dropna().iloc[0]) if c.city_value.notna().any() else np.nan
            detail = [f"{_m_fmt(v, measure)} vs {_m_fmt(city, measure)} city-wide" for v in c.value]
        elif mode == "hotspots":
            lisa = (data.lisa_rates(level, fy)[0] if hotvar == HOT_RATE
                    else data.lisa_category(level, fy, hotvar, measure)[0])
            cls = lisa.set_index("unit").lisa_class.reindex(locs).fillna("Not significant")
            val = cls.map(LISA_INDEX).astype(float)
            detail = cls.tolist()
        else:
            col = "smoothed" if mode == "rate" else "high_pct"
            val = r[col]
            detail = ([f"<b>{_fmt(v, '.2f')}</b> violations per inspection" for v in val] if mode == "rate"
                      else [f"<b>{_fmt(v, '.0f')}%</b> of inspections with a high-severity violation" for v in val])
        z = [float(v) if k and v == v else None for v, k in zip(val, ok)]
        text = [f"<b>{u.at[k, 'name']}</b><br>{y}: {d}<br>{ni:,} inspections" for k, d, ni in zip(locs, detail, n)]
        frames.append({"year": y, "z": z, "text": text, "city": round(m, 2) if m == m else None})

    # One color scale for the whole playback
    if mode == "category":
        zmin, zmax, scale = -LQ_CLIP, LQ_CLIP, theme.DIVERGING
        bar = dict(title=dict(text=_m_vs(measure), side="top"), **RATIO_TICKS)
    elif mode == "hotspots":
        order = sorted(LISA_INDEX, key=LISA_INDEX.get)
        zmin, zmax, scale, bar = 0, 4, [], None
        for i, k in enumerate(order):
            scale += [[max(0, (i - 0.5) / 4), LISA_COLORS[k]], [min(1, (i + 0.5) / 4), LISA_COLORS[k]]]
    else:
        allv = np.array([v for fr in frames for v in fr["z"] if v is not None])
        zmin, zmax = (np.percentile(allv, [2, 98]) if len(allv) else (0, 1))
        scale = theme.SEQUENTIAL
        bar = dict(title=dict(text="Violations per<br>inspection" if mode == "rate" else "% inspections w/<br>high-severity",
                              side="top"), tickformat=".1f" if mode == "rate" else ".0f")

    gj = data.geojson(level)
    fig = go.Figure()
    fig.add_trace(go.Choroplethmap(      # grey base: shows wherever a year has too few inspections
        geojson=gj, locations=locs, z=np.zeros(len(locs)), showscale=False,
        colorscale=[[0, theme.NO_DATA], [1, theme.NO_DATA]],
        marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.75),
        text=[f"<b>{nm}</b><br>Too few inspections this year" for nm in u.name], hovertemplate="%{text}<extra></extra>",
        name=""))
    fig.add_trace(go.Choroplethmap(
        geojson=gj, locations=locs, z=frames[0]["z"], zmin=float(zmin), zmax=float(zmax), colorscale=scale,
        showscale=bar is not None, marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.9),
        text=frames[0]["text"], hovertemplate="%{text}<extra></extra>", name="",
        colorbar=dict(thickness=10, len=0.45, x=0.01, y=0.98, xanchor="left", yanchor="top",
                      bgcolor="rgba(252,252,251,0.9)", **(bar or {}))))
    if selected is not None:
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=[selected], z=[0], showscale=False, hoverinfo="skip",
            colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
            marker=dict(line=dict(color=theme.INK, width=3)), name=""))
    center, zoom = _view(level, selected)
    fig.update_layout(
        map=dict(style="carto-positron", center=center, zoom=zoom),
        margin=dict(l=0, r=0, t=0, b=0), uirevision=f"{level}-{selected}", showlegend=False,
    )
    for fr in frames:
        fr["city_label"] = f"City {fr['city']:.2f}" if fr["city"] is not None else ""
    return theme.themed(fig, dark), {"frames": frames, "blend": mode != "hotspots",
                                     "blend_ms": int(PLAY_INTERVAL_MS * 0.45)}


@callback(
    Output("q3-map", "figure", allow_duplicate=True), Output("q3-frames", "data"), Output("q3-frame-i", "data"),
    Output("q3-playing", "data"), Output("q3-tick", "disabled"), Output("q3-play", "children"),
    Output("q3-map-note", "children", allow_duplicate=True), Output("q3-year-badge", "style"),
    Output("q3-badge-year", "children", allow_duplicate=True), Output("q3-badge-city", "children", allow_duplicate=True),
    Input("q3-play", "n_clicks"), Input("q3-play-end", "data"),
    *FILTER_INPUTS, Input("q3-level", "value"), Input("q3-mode", "value"), Input("q3-category", "value"),
    Input("q3-hotvar", "value"), Input("q3-selected", "data"), Input("theme", "data"), Input("q3-measure", "value"),
    State("q3-playing", "data"), prevent_initial_call=True,
)
def _play(_n, _end, years, routine, severity, groups, mix, level, mode, category, hotvar, selected, dark, measure,
          playing):
    stop = (None, None, False, True, PLAY_LABEL, no_update, {"display": "none"}, "", "")
    if ctx.triggered_id != "q3-play":
        # playback finished, or a control changed mid-playback: hand the map back to _render
        return (no_update, *stop) if playing else (no_update,) * 10
    if playing:
        return (no_update, *stop)
    f = data.Filters.from_inputs(years, routine, severity, groups, mix)
    fig, frames = _playback(level, f, mode, category, hotvar or HOT_RATE, selected, dark, measure or "share")
    first, last = frames["frames"][0]["year"], frames["frames"][-1]["year"]
    note = (f"Playing {first}\u2013{last}, one year at a time, on a fixed color scale so years can be compared. "
            f"Grey: fewer than {data.MIN_INSPECTIONS} inspections that year. Other panels keep the selected years.")
    fr0 = frames["frames"][0]
    return fig, frames, 0, True, False, STOP_LABEL, note, {}, str(fr0["year"]), fr0["city_label"]


# Browser side: advance one year per tick by recoloring the existing map.
clientside_callback(
    """
    function(n, frames, i) {
        const nu = window.dash_clientside.no_update;
        if (!frames || i === null || i === undefined) { return [nu, nu, nu, nu]; }
        const next = i + 1, list = frames.frames;
        if (next >= list.length) { return [nu, Date.now(), nu, nu]; }  // done: server restores the map
        const gd = document.querySelector('#q3-map .js-plotly-plot');
        const a = list[i].z, b = list[next].z, fr = list[next];
        const out = [next, nu, String(fr.year), fr.city_label];
        if (!gd || !window.Plotly) { return out; }
        if (!frames.blend) {
            Plotly.restyle(gd, {z: [b], text: [fr.text]}, [1]);
            return out;
        }
        // Blend colors where both years have data; units gaining/losing data switch at the end
        const both = a.map((v, k) => v !== null && b[k] !== null);
        const t0 = performance.now(), dur = frames.blend_ms;
        if (gd._q3raf) { cancelAnimationFrame(gd._q3raf); }
        const step = (now) => {
            const t = Math.min(1, (now - t0) / dur), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
            const z = t < 1 ? a.map((v, k) => both[k] ? v + (b[k] - v) * e : v) : b;
            Plotly.restyle(gd, t < 1 ? {z: [z]} : {z: [b], text: [fr.text]}, [1]);
            if (t < 1) { gd._q3raf = requestAnimationFrame(step); }
        };
        gd._q3raf = requestAnimationFrame(step);
        return out;
    }
    """,
    Output("q3-frame-i", "data", allow_duplicate=True), Output("q3-play-end", "data"),
    Output("q3-badge-year", "children", allow_duplicate=True), Output("q3-badge-city", "children", allow_duplicate=True),
    Input("q3-tick", "n_intervals"), State("q3-frames", "data"), State("q3-frame-i", "data"),
    prevent_initial_call=True,
)


@callback(
    Output("q3-mode", "value"), Output("q3-category", "value"), Output("q3-hotvar", "value"),
    Input("q3-heatmap", "clickData"), Input("q3-moran", "clickData"), prevent_initial_call=True,
)
def _map_violation_type(heat_click, moran_click):
    if ctx.triggered_id == "q3-moran" and moran_click:
        cat = moran_click["points"][0]["customdata"][0]
        return "hotspots", cat, cat
    if heat_click:
        return "category", heat_click["points"][0]["customdata"][0], no_update
    return no_update, no_update, no_update


@callback(
    Output("q3-selected", "data"), Output("q3-search", "value"),
    Input("q3-map", "clickData"), Input("q3-search", "value"), Input("q3-table", "active_cell"),
    Input("q3-funnel", "clickData"), Input("q3-heatmap", "clickData"), Input("q3-intensity", "clickData"),
    Input("q3-level", "value"), Input("q3-facility-close", "n_clicks"),
    State("q3-table", "derived_viewport_data"), State("q3-selected", "data"),
)
def _select(map_click, search, cell, funnel_click, heat_click, intensity_click, level, _close, viewport, current):
    trig = ctx.triggered_id
    if trig is None or trig == "q3-level":
        return None, None
    if trig == "q3-facility-close":            # closing a card clears a restaurant left in the search box
        return no_update, (None if _parse_facility(search) is not None else no_update)
    unit = current
    if trig == "q3-search":
        if _parse_facility(search) is not None:
            return no_update, no_update        # a restaurant: _pick_facility opens its card
        unit = _parse_unit(search, level)
    elif trig == "q3-map" and map_click:
        pt = map_click["points"][0]
        if "location" not in pt:          # a facility dot: handled by _pick_facility
            return no_update, no_update
        unit = pt["location"]
    elif trig == "q3-table" and cell and viewport:
        unit = viewport[cell["row"]]["unit"]
    elif trig in ("q3-funnel", "q3-intensity") and (click := funnel_click if trig == "q3-funnel" else intensity_click):
        cd = click["points"][0].get("customdata")
        if cd:
            unit = cd[0]
    elif trig == "q3-heatmap" and heat_click:
        name = heat_click["points"][0]["y"]
        u = data.units(level)
        hit = u[u.name == name]
        if len(hit):
            unit = hit.unit.iloc[0]
    if isinstance(unit, (np.integer,)):
        unit = int(unit)
    if level == "neighborhood" and isinstance(unit, str) and unit.isdigit():
        unit = int(unit)
    return unit, _unit_value(unit)


@callback(
    Output("q3-map", "figure"), Output("q3-map-note", "children"),
    Output("q3-profile", "children"), Output("q3-funnel", "figure"), Output("q3-table", "data"),
    Output("q3-table", "columns"), Output("q3-table", "style_data_conditional"), Output("q3-heatmap", "figure"),
    Output("q3-moran", "figure"), Output("q3-intensity", "figure"),
    Output("q3-heatmap-title", "children"), Output("q3-heatmap-sub", "children"), Output("q3-moran-sub", "children"),
    Output("q3-ans-rates", "children"), Output("q3-ans-rates-head", "children"), Output("q3-ans-rates-figs", "children"),
    Output("q3-ans-cluster", "children"), Output("q3-ans-cluster-head", "children"),
    Output("q3-ans-cluster-figs", "children"),
    Output("q3-ans-compare", "children"), Output("q3-ans-compare-head", "children"),
    Output("q3-ans-compare-figs", "children"),
    *FILTER_INPUTS, Input("q3-level", "value"), Input("q3-mode", "value"), Input("q3-category", "value"),
    Input("q3-hotvar", "value"), Input("q3-points", "value"), Input("q3-selected", "data"), Input("theme", "data"),
    Input("q3-playing", "data"), Input("q3-measure", "value"),
)
def _render(years, routine, severity, groups, mix, level, mode, category, hotvar, points, selected, dark, playing,
            measure):
    measure = measure or "share"
    unit_word = "area" if level == "area" else "neighborhood"
    heat_title = f"Violation mix, {unit_word} by {unit_word}"
    heat_sub = (f"Which violation types are unusually common (red) or rare (blue) in each {unit_word}. "
                "Select a column to map it.")
    moran_sub = "Blue bars: types concentrated in certain parts of the city. Select one to map it."
    try:
        f = data.Filters.from_inputs(years, routine, severity, groups, mix)
        r, m = data.unit_rates(level, f)
        cats = data.unit_categories(level, f, measure)
    except DataUnavailable as e:
        empty = theme.themed(_empty_fig(str(e)), dark)
        return (empty, "", [], empty, [], [], [], empty, empty, empty, heat_title, heat_sub, moran_sub,
                str(e), str(e), [], "", "", [], "", "", [])

    fig_map = _map_figure(level, f, r, m, mode, category, cats, selected, points or "off", hotvar or HOT_RATE, measure)
    lisa_rate, gi, gp = data.lisa_rates(level, f)
    lisa_sel = lisa_rate.loc[lisa_rate.unit == selected, "lisa_class"]
    grey = html.Span([html.Span(className="sw", style={"background": theme.c(theme.NO_DATA, dark)}),
                      "too few inspections"], className="note-item")
    if mode == "hotspots":
        note = html.Div(className="legend-swatches", children=[
            html.Span([html.Span(className="sw", style={"background": theme.c(LISA_COLORS[k], dark)}), k])
            for k in data.LISA_CLASSES] + [grey])
    elif mode == "category":
        note = [f"“{category}” compared with the city. ", grey]
    elif mode == "high":
        note = ["Share of inspections with a high-severity violation. ", grey]
    else:
        note = [f"Neighborhood color: {_rate_label(f)}. ", grey]
    if not playing and points in ("high", "all"):
        dot = html.Span([html.Span(className="sw sw-dot"),
                         (f"restaurants at {HIGH_RATIO:g}×+ their type's average (bigger = worse)"
                          if points == "high" else "every restaurant")], className="note-item")
        note = [*(note if isinstance(note, list) else [note]), " ", dot, " · click a dot for its history"]

    rows, cols = _table(level, r, f)
    sel_name = r.loc[r.unit == selected, "name"]
    hl_bg = theme.c("#fdf0ea", dark)
    below = "#86b6ef" if theme.is_dark(dark) else theme.BELOW
    style = [{"if": {"filter_query": '{flag} = "Above city"', "column_id": "flag"},
              "color": theme.c(theme.ABOVE, dark), "fontWeight": 600},
             {"if": {"filter_query": '{flag} = "Below city"', "column_id": "flag"}, "color": below, "fontWeight": 600},
             {"if": {"filter_query": '{flag} = "Insufficient data"'}, "color": theme.MUTED},
             {"if": {"state": "active"}, "backgroundColor": hl_bg, "border": "none"}]
    if len(sel_name):
        style.append({"if": {"filter_query": '{name} = "' + sel_name.iloc[0].replace('"', '') + '"'},
                      "backgroundColor": hl_bg, "fontWeight": 600})

    cm = data.category_moran(level, f, measure)
    T = lambda fig: theme.themed(fig, dark)  # noqa: E731
    if playing:   # the playback callback owns the map and its note
        fig_map, note = no_update, no_update
    else:
        fig_map = T(fig_map)
    return (fig_map, note,
            _profile(level, f, r, m, cats, selected, dark, lisa_sel.iloc[0] if len(lisa_sel) else None, measure),
            T(_funnel_figure(r, m, selected, f)), rows, cols, style,
            T(_heatmap_figure(level, r, cats, selected, measure)), T(_moran_figure(cm)),
            T(_intensity_figure(r, m, selected, f)), heat_title, heat_sub, moran_sub,
            _answer_rates(level, f, r, m), *_head_rates(level, f, r, m),
            _answer_cluster(level, f, cats, cm, gi, gp, lisa_rate, measure), *_head_cluster(level, cats, cm, measure),
            _answer_compare(f, measure), *_head_compare(f, measure))


@callback(Output("q3-filter-summary", "children"), *FILTER_INPUTS, Input("q3-level", "value"))
def _filter_summary(_years, routine, severity, groups, mix, level):
    """What the collapsed filters are set to, so hidden settings are never a surprise."""
    sev = ", ".join(s.title() for s in severity) + " severity" if severity else "all severities"
    grp = (groups[0] if len(groups) == 1 else f"{len(groups)} facility groups") if groups else "all facility types"
    parts = ["routine inspections" if routine else "all inspections", sev, grp,
             "areas" if level == "area" else "neighborhoods"]
    if mix:
        parts.append("mix-adjusted")
    return " · ".join(parts)


@callback(Output("q3-compare-sub", "children"), Input("q3-measure", "value"))
def _compare_sub(measure):
    what = "share of violations" if measure != "rate" else "citations per 100 inspections"
    tick = "share" if measure != "rate" else "rate"
    return f"Pick two or three places. Bars show {what} by type; the tick is the city-wide {tick}."


@callback(Output("q3-compare-out", "children"), *FILTER_INPUTS, Input("q3-compare", "value"),
          Input("theme", "data"), Input("q3-measure", "value"), State("q3-level", "value"))
def _compare(years, routine, severity, groups, mix, chosen, dark, measure, level):
    measure = measure or "share"
    chosen = (chosen or [])[:3]
    if len(chosen) < 2:
        return html.Div("Choose two or three to compare, or try the Downtown vs. Oakland shortcut.", className="hint")
    try:
        f = data.Filters.from_inputs(years, routine, severity, groups, mix)
        r, m = data.unit_rates(level, f)
        cats = data.unit_categories(level, f, measure)
    except DataUnavailable as e:
        return html.Div(str(e), className="empty")
    r = r.set_index("unit")
    chosen = [c for c in chosen if c in r.index]
    if len(chosen) < 2:
        return html.Div("Those selections aren't available at this level.", className="hint")

    cards = []
    for i, u in enumerate(chosen):
        row = r.loc[u]
        cards.append(html.Div(className="card compare-card", children=[
            html.Div([html.Span(className="dot", style={"background": theme.c(theme.SERIES[i], dark)}), row["name"]],
                     className="compare-name"),
            stat("Smoothed rate" + (", mix-adjusted" if f.adjust_mix else ""),
                 f"{row.smoothed:.2f}" if row.inspections else "\u2013",
                 f"{fmt_int(row.inspections)} inspections \u00b7 {row.high_pct:.0f}% high-severity"
                 if row.inspections else "No inspections in these filters"),
            html.Div(f"{_fmt(row.intensity, '.2f')} inspections per facility per year \u00b7 "
                     f"{_fmt(row.mix_ratio, '.2f')}\u00d7 what its facility mix predicts", className="hint"),
            html.Div(_flag_chip(row.flag), style={"marginTop": "8px"}),
        ]))

    c = cats[cats.unit.isin(chosen)]
    if c.empty:
        return html.Div(cards, className="grid grid-3" if len(chosen) == 3 else "grid grid-2")
    wide = c.pivot(index="violation_category", columns="unit", values="value").reindex(columns=chosen).fillna(0)
    city = c.groupby("violation_category").city_value.first()
    top = (wide.max(axis=1) - wide.min(axis=1)).nlargest(10).index[::-1]
    suffix, ratio_word = _m_unit(measure), ("LQ" if measure == "share" else "rate ratio")
    fig = go.Figure()
    for i, u in enumerate(chosen):
        sub = c[c.unit == u].set_index("violation_category").reindex(top)
        fig.add_trace(go.Bar(
            y=[_short(t, 34) for t in top], x=wide.loc[top, u] * 100, orientation="h", name=r.loc[u, "name"],
            marker=dict(color=theme.SERIES[i], line=dict(color=theme.SURFACE, width=1)),
            customdata=np.stack([sub.c.fillna(0).astype(int), [_fmt(v, ".2f") for v in sub.ratio],
                                 [_sig_word(v) for v in sub.q]], axis=-1),
            hovertemplate=(f"<b>{r.loc[u, 'name']}</b><br>%{{x:.1f}}{suffix} · {ratio_word} %{{customdata[1]}} "
                           "vs city (%{customdata[2]})<br>%{customdata[0]:,} citations<extra></extra>"),
        ))
    fig.add_trace(go.Scatter(y=[_short(t, 34) for t in top], x=city.reindex(top) * 100, mode="markers", name="City-wide",
                             marker=dict(symbol="line-ns", size=16, line=dict(color=theme.INK_2, width=2.5)),
                             hovertemplate="City-wide: %{x:.1f}" + suffix + "<extra></extra>"))
    fig.update_layout(barmode="group", height=110 + 34 * len(top) * (0.6 + 0.25 * len(chosen)), bargap=0.3,
                      bargroupgap=0.08,
                      xaxis=dict(ticksuffix="%" if measure == "share" else "", title=_m_axis(measure)),
                      yaxis=dict(showgrid=False), margin=dict(l=8, r=8, t=36, b=8))
    return html.Div([
        html.Div(cards, className="grid grid-3" if len(chosen) == 3 else "grid grid-2"),
        dcc.Graph(figure=theme.themed(fig, dark), config=QUIET),
    ])



@callback(Output("q3-facility", "data"),
          Input("q3-map", "clickData"), Input("q3-facility-close", "n_clicks"), Input("q3-search", "value"),
          Input({"type": "q3-fac-link", "index": dash.ALL}, "n_clicks"), prevent_initial_call=True)
def _pick_facility(click, _close, searched, _links):
    trig = ctx.triggered_id
    if trig == "q3-facility-close":
        return None
    if trig == "q3-search":
        fid = _parse_facility(searched)
        return fid if fid is not None else no_update
    if isinstance(trig, dict):                # a restaurant in the profile's list
        # The list re-renders with the profile; new buttons arrive with n_clicks = 0 and are not a click.
        if not ctx.triggered or not ctx.triggered[0]["value"]:
            return no_update
        return int(trig["index"])
    pt = (click or {}).get("points", [{}])[0]
    if "location" in pt or "lat" not in pt or not pt.get("customdata"):
        return no_update                      # a neighborhood polygon, not a facility dot
    try:
        return int(pt["customdata"][0])
    except (TypeError, ValueError):
        return no_update


@callback(Output("q3-funnel-wrap", "style"), Output("q3-intensity-wrap", "style"), Output("q3-funnel-sub", "style"),
          Output("q3-intensity-sub", "style"), Output("q3-rate-title", "children"), Input("q3-rate-view", "value"))
def _rate_view(view):
    show, hide = {}, {"display": "none"}
    if view == "intensity":
        return hide, show, hide, show, "Inspection frequency against rate"
    return show, hide, show, hide, "Rate against inspection volume"


@callback(Output("q3-facility-wrap", "style"), Output("q3-facility-head", "children"),
          Output("q3-facility-body", "children"), Output("q3-facility-opened", "data"),
          Input("q3-facility", "data"), *FILTER_INPUTS, Input("theme", "data"))
def _facility(fid, years, routine, severity, groups, mix, dark):
    if fid is None:
        return {"display": "none"}, [], [], no_update
    # Only a newly picked facility scrolls the card into view, not a filter or theme change.
    opened = fid if ctx.triggered_id == "q3-facility" else no_update
    try:
        f = data.Filters.from_inputs(years, routine, severity, groups, mix)
        head, body = _facility_card(int(fid), f, dark)
    except DataUnavailable as e:
        return {}, [], html.Div(str(e), className="empty"), opened
    return {}, head, body, opened


# Bring the facility card into view once it has rendered (it opens below the map).
clientside_callback(
    """
    function(fid) {
        if (fid !== null && fid !== undefined) {
            requestAnimationFrame(() => {
                const el = document.getElementById('q3-facility-wrap');
                if (el) { el.scrollIntoView({behavior: 'smooth', block: 'start'}); }
            });
        }
        return window.dash_clientside.no_update;
    }
    """,
    Output("q3-facility-wrap", "title"), Input("q3-facility-opened", "data"), prevent_initial_call=True,
)
