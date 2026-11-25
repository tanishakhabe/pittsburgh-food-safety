"""Q3 - Neighborhood Explorer.

How do violation rates differ across Pittsburgh neighborhoods, and do violation
types cluster geographically, accounting for inspection frequency?

All views are linked through one selection store (q3-selected): clicking the map,
searching, clicking a funnel dot, a table row or a heatmap row selects that unit.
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
                 Input("q3-severity", "value"), Input("q3-groups", "value")]
MODES = [{"label": "Violation rate", "value": "rate"},
         {"label": "High severity", "value": "high"},
         {"label": "Violation type", "value": "category"},
         {"label": "Hot spots", "value": "hotspots"}]
HOT_RATE = "__rate__"
PLAY_INTERVAL_MS = 1400   # time on each year; the color blend takes ~45% of it
PLAY_LABEL = [html.Span(className="icon icon-play"), "Play years"]
STOP_LABEL = [html.Span(className="icon icon-stop"), "Stop"]
LISA_COLORS = {"Hot spot": theme.ABOVE, "Cold spot": theme.BELOW, "High among low": "#ee8f8b",
               "Low among high": theme.BLUE[300], "Not significant": theme.DIV_NEUTRAL}
FAC_SCALE = [[0.0, "#fde3d6"], [0.5, "#eb6834"], [1.0, "#8f3410"]]   # 2nd sequential context = orange
LQ_CLIP = 1.5   # log2 scale: ±1.5 ≈ 0.35× … 2.8× the city share


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def layout(**_):
    try:
        cats = data.violation_categories()
        filters = filter_bar("q3")
    except DataUnavailable as e:
        return html.Div(className="card empty", children=str(e))

    return html.Div([
        page_header(
            "Research question 3", "Violation rates across Pittsburgh neighborhoods",
            "How violation rates differ between neighborhoods, and whether violation types cluster geographically "
            "once inspection frequency is accounted for.",
            aside=dcc.Link(["Methods", html.Span(className="icon icon-arrow")], href="/methods",
                           className="link-arrow")),
        filters,
        html.Div(id="q3-kpis", className="card stat-strip"),

        html.Div(className="grid grid-main", children=[
            html.Section(className="card panel", children=[
                html.Div(className="toolbar", children=[
                    dcc.RadioItems(id="q3-mode", className="segmented", value="rate", inline=True, options=MODES),
                    html.Div(className="spacer"),
                    dcc.RadioItems(id="q3-level", className="segmented", value="neighborhood", inline=True,
                                   options=[{"label": "Neighborhoods", "value": "neighborhood"},
                                            {"label": "Areas", "value": "area"}]),
                ]),
                html.Div(className="toolbar", children=[
                    html.Div(className="grow", children=dcc.Dropdown(
                        id="q3-search", placeholder="Search a neighborhood\u2026", clearable=True, searchable=True)),
                    html.Div(id="q3-category-wrap", className="grow", style={"display": "none"},
                             children=dcc.Dropdown(id="q3-category", options=cats, value=cats[0], clearable=False)),
                    html.Div(id="q3-hotvar-wrap", className="grow", style={"display": "none"},
                             children=dcc.Dropdown(
                                 id="q3-hotvar", clearable=False, value=HOT_RATE,
                                 options=[{"label": "Overall violation rate", "value": HOT_RATE}]
                                 + [{"label": c, "value": c} for c in cats])),
                    dcc.Checklist(id="q3-points", className="switch",
                                  options=[{"label": "Facilities", "value": "on"}], value=[]),
                    html.Button(PLAY_LABEL, id="q3-play", className="btn", n_clicks=0,
                                title="Step through one year at a time"),
                    dcc.Interval(id="q3-tick", interval=PLAY_INTERVAL_MS, disabled=True),
                    dcc.Store(id="q3-playing", data=False), dcc.Store(id="q3-frames"),
                    dcc.Store(id="q3-frame-i"), dcc.Store(id="q3-play-end"),
                ]),
                html.Div(className="map-frame", children=[dcc.Loading(
                    type="dot", color=theme.SERIES[0], delay_show=400, children=dcc.Graph(
                        id="q3-map", config={**theme.GRAPH_CONFIG, "scrollZoom": True}, style={"height": "600px"})),
                    html.Div(id="q3-year-badge", className="year-badge", style={"display": "none"}, children=[
                        html.Div(id="q3-badge-year", className="yb-year"),
                        html.Div(id="q3-badge-city", className="yb-city")]),
                ]),
                html.Div(id="q3-map-note", className="map-legend-note"),
            ]),
            html.Section(className="card panel", id="q3-profile"),
        ]),

        panel("Compare", "Up to three neighborhoods or areas, on the violation types where they differ most. "
              "The tick marks the city-wide share.",
              actions=html.Button("Downtown vs. Oakland", id="q3-quick", className="btn", n_clicks=0),
              children=[
                  html.Div(className="toolbar", children=html.Div(className="grow", children=dcc.Dropdown(
                      id="q3-compare", multi=True, placeholder="Choose two or three\u2026"))),
                  html.Div(id="q3-compare-out"),
              ]),

        html.Div(className="grid grid-2", children=[
            panel("Rate against inspection volume",
                  "Points outside the funnel differ from the city rate beyond chance.",
                  dcc.Graph(id="q3-funnel", config=theme.GRAPH_CONFIG, style={"height": "440px"})),
            panel("Ranking", "Sorted by smoothed rate. Select a row to open its profile.",
                  children=dash_table.DataTable(
                      id="q3-table", sort_action="native", page_size=12, style_as_list_view=True,
                      style_table={"overflowX": "auto"},
                      style_data={"whiteSpace": "nowrap", "overflow": "hidden", "textOverflow": "ellipsis"},
                      style_header={"whiteSpace": "nowrap"},
                      style_cell={"fontFamily": theme.FONT, "fontSize": 13, "padding": "8px 7px",
                                  "textAlign": "left", "border": "none"},
                      style_cell_conditional=[{"if": {"column_type": "numeric"}, "textAlign": "right",
                                               "fontVariantNumeric": "tabular-nums"},
                                              {"if": {"column_id": "name"}, "maxWidth": "150px"},
                                              {"if": {"column_id": "area"}, "maxWidth": "100px"},
                                              {"if": {"column_id": "rank"}, "width": "30px", "color": theme.MUTED}],
                  )),
        ]),

        panel("Violation mix by neighborhood",
              "Each violation type's share of a neighborhood's violations relative to the city-wide share. Only "
              "significant differences are colored. Select a column to map it.",
              dcc.Graph(id="q3-heatmap", config=theme.GRAPH_CONFIG)),

        panel("Which violation types cluster geographically?",
              "Moran's I for each type's share of violations, with bordering neighborhoods as neighbors. "
              "Highlighted bars are significant (p < 0.05). Select a bar to map its hot spots.",
              [html.Div(id="q3-cluster-note", className="cluster-note"),
               dcc.Graph(id="q3-moran", config=theme.GRAPH_CONFIG)]),
        dcc.Store(id="q3-selected"),
    ])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _rate_label(f: data.Filters) -> str:
    return "violations per routine inspection" if f.routine_only else "violations per inspection"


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
def _map_figure(level, f, r, m, mode, category, cats, selected, show_points, hotvar=HOT_RATE):
    gj = data.geojson(level)
    unit_word = "area" if level == "area" else "neighborhood"
    ok, thin = r[r.sufficient], r[~r.sufficient]
    fig = go.Figure()

    if mode == "hotspots":
        lisa = (data.lisa_rates(level, f)[0] if hotvar == HOT_RATE else data.lisa_category(level, f, hotvar)[0])
        ok = ok.merge(lisa[["unit", "lisa_class", "lisa_p"]], on="unit", how="left")
        ok["lisa_class"] = ok.lisa_class.fillna("Not significant")
        what = "violation rate" if hotvar == HOT_RATE else f"share of {hotvar}"
        for cls in data.LISA_CLASSES[::-1]:            # not-significant first so colored units draw on top
            g = ok[ok.lisa_class == cls]
            if g.empty:
                continue
            fig.add_trace(go.Choroplethmap(
                geojson=gj, locations=g.unit, z=np.zeros(len(g)), showscale=False,
                colorscale=[[0, LISA_COLORS[cls]], [1, LISA_COLORS[cls]]],
                marker=dict(line=dict(color=theme.SURFACE, width=0.8),
                            opacity=0.9 if cls != "Not significant" else 0.6),
                customdata=np.stack([g.name, g.area, g.smoothed.round(2), g.lisa_p.fillna(1).round(3)], axis=-1),
                hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                               f"<b>{cls}</b> for {what}<br>"
                               "Smoothed rate %{customdata[2]} · p = %{customdata[3]}<extra></extra>"),
                name=cls,
            ))
    elif mode == "category":
        c = cats[cats.violation_category == category].set_index("unit")
        ok = ok.assign(lq=ok.unit.map(c.lq), z=ok.unit.map(c.z), share=ok.unit.map(c.share) * 100,
                       count=ok.unit.map(c.c).fillna(0), city_share=float(c.city_share.iloc[0] * 100) if len(c) else 0)
        ok = ok.assign(color=np.clip(np.log2(ok.lq.replace(0, np.nan).fillna(2 ** -LQ_CLIP)), -LQ_CLIP, LQ_CLIP))
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=ok.unit, z=ok.color, zmin=-LQ_CLIP, zmax=LQ_CLIP, colorscale=theme.DIVERGING,
            marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.85),
            customdata=np.stack([ok.name, ok.area, ok.lq.round(2), ok.share.round(1), ok.city_share.round(1),
                                 ok.z.round(1), ok["count"].astype(int), ok.inspections.astype(int)], axis=-1),
            hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                           f"<b>{category}</b><br>"
                           "%{customdata[3]}% of violations here vs %{customdata[4]}% city-wide<br>"
                           "Location quotient %{customdata[2]} (z = %{customdata[5]})<br>"
                           "%{customdata[6]:,} citations · %{customdata[7]:,} inspections<extra></extra>"),
            colorbar=dict(title=dict(text="vs city share", side="top"), thickness=10, len=0.45, x=0.01, y=0.98,
                          xanchor="left", yanchor="top", bgcolor="rgba(252,252,251,0.9)",
                          tickvals=[-1.5, -1, 0, 1, 1.5], ticktext=["0.35×", "0.5×", "same", "2×", "2.8×"]),
            name="",
        ))
    else:
        col, title, fmt = (("smoothed", "Violations per<br>inspection", ".2f") if mode == "rate"
                           else ("high_pct", "% inspections w/<br>high-severity", ".0f"))
        fig.add_trace(go.Choroplethmap(
            geojson=gj, locations=ok.unit, z=ok[col], colorscale=theme.SEQUENTIAL,
            marker=dict(line=dict(color=theme.SURFACE, width=0.8), opacity=0.85),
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

    if show_points:
        fac = data.unit_facilities(level, selected) if selected is not None else data.facilities()
        if len(fac):
            per = (fac.violations / fac.inspections.replace(0, np.nan)).round(2).fillna(0)
            focused = selected is not None
            fig.add_trace(go.Scattermap(
                lon=fac.lon, lat=fac.lat, mode="markers",
                marker=dict(size=np.clip(4 + np.sqrt(fac.inspections) * 1.6, 6, 16) if focused else 5,
                            color=per.clip(upper=8), cmin=0, cmax=8, colorscale=FAC_SCALE,
                            opacity=0.9 if focused else 0.6,
                            colorbar=dict(title=dict(text="Facility<br>violations /<br>inspection", side="top"),
                                          thickness=10, len=0.4, x=0.99, y=0.98, xanchor="right", yanchor="top",
                                          bgcolor="rgba(252,252,251,0.9)", tickvals=[0, 2, 4, 6, 8],
                                          ticktext=["0", "2", "4", "6", "8+"])),
                customdata=np.stack([fac.facility_name, fac.address.fillna(""), fac.category,
                                     fac.inspections, fac.violations, per], axis=-1),
                hovertemplate=("<b>%{customdata[0]}</b><br>%{customdata[1]}<br>%{customdata[2]}<br>"
                               "%{customdata[3]} inspections · %{customdata[4]} violations "
                               "(%{customdata[5]} per inspection, all years)<extra></extra>"),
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


def _funnel_figure(r, m, selected, f):
    d = r[r.sufficient & r.inspections.gt(0)]
    if d.empty:
        return _empty_fig("No neighborhoods have enough inspections in these filters")
    n = np.geomspace(max(d.inspections.min() * 0.8, 5), d.inspections.max() * 1.25, 120)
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
            x=g.inspections, y=g.rate, mode="markers", name=flag,
            marker=dict(size=10, color=color, line=dict(color=theme.SURFACE, width=2)),
            customdata=np.stack([g.unit, g.name, g.ci_lo.round(2), g.ci_hi.round(2)], axis=-1),
            hovertemplate=("<b>%{customdata[1]}</b><br>%{y:.2f} violations per inspection "
                           "(95% CI %{customdata[2]}–%{customdata[3]})<br>%{x:,} inspections<extra></extra>"),
        ))
    if selected is not None and (sel := d[d.unit == selected]).shape[0]:
        fig.add_trace(go.Scatter(
            x=sel.inspections, y=sel.rate, mode="markers+text", text=sel.name, textposition="top center",
            textfont=dict(color=theme.INK, size=12), hoverinfo="skip", showlegend=False,
            marker=dict(size=17, color="rgba(0,0,0,0)", line=dict(color=theme.HIGHLIGHT, width=3)),
        ))
    fig.update_layout(
        xaxis=dict(type="log", title="Inspections (log scale)", showgrid=False),
        yaxis=dict(title=_rate_label(f).capitalize(), rangemode="tozero"),
        legend=dict(y=1.08), margin=dict(l=8, r=8, t=36, b=8), hovermode="closest",
    )
    return fig


def _heatmap_figure(level, r, cats, selected):
    ok = r[r.sufficient].copy()
    if ok.empty or cats.empty:
        return _empty_fig("Not enough data in these filters", 320)
    note = ""
    if level == "neighborhood" and len(ok) > 40:
        ok = ok.nlargest(40, "inspections")
        note = "Showing the 40 neighborhoods with the most inspections"
    ok = ok.sort_values("smoothed", ascending=True)              # highest rate at the top
    order = cats.groupby("violation_category").c.sum().sort_values(ascending=False).index.tolist()
    c = cats[cats.unit.isin(ok.unit)]
    piv = lambda col: c.pivot(index="unit", columns="violation_category", values=col).reindex(index=ok.unit, columns=order)
    lq, z, cnt, share, city = piv("lq"), piv("z"), piv("c"), piv("share"), piv("city_share")
    color = np.clip(np.log2(lq.replace(0, np.nan).fillna(2 ** -LQ_CLIP)), -LQ_CLIP, LQ_CLIP)
    color = color.where(z.abs() >= 2, 0)
    names = ok.name.tolist()
    custom = np.dstack([
        np.tile(np.array(order, dtype=object), (len(names), 1)),
        cnt.fillna(0).astype(int).to_numpy(), (share * 100).round(1).to_numpy(), (city * 100).round(1).to_numpy(),
        lq.round(2).to_numpy(), z.round(1).to_numpy(),
        np.where(z.abs() >= 2, "significant", "not significant").astype(object),
    ])
    fig = go.Figure(go.Heatmap(
        z=color.to_numpy(), x=[_short(o, 22) for o in order], y=names, zmin=-LQ_CLIP, zmax=LQ_CLIP,
        colorscale=theme.DIVERGING, xgap=2, ygap=2, customdata=custom,
        colorbar=dict(title=dict(text="vs city", side="top"), thickness=10, len=0.5, tickvals=[-1.5, -1, 0, 1, 1.5],
                      ticktext=["0.35×", "0.5×", "same", "2×", "2.8×"]),
        hovertemplate=("<b>%{y}</b> · %{customdata[0]}<br>%{customdata[2]}% of violations here vs "
                       "%{customdata[3]}% city-wide<br>LQ %{customdata[4]} · z = %{customdata[5]} "
                       "(%{customdata[6]})<br>%{customdata[1]:,} citations<extra></extra>"),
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
    sig = (d.p < 0.05).to_numpy()
    fig = go.Figure(go.Bar(
        x=d.moran_i, y=[_short(c, 34) for c in d.violation_category], orientation="h",
        marker=dict(color=np.where(sig, theme.SERIES[0], theme.WITHIN), line=dict(color=theme.SURFACE, width=1)),
        customdata=np.stack([d.violation_category, d.p.round(3), d.citations,
                             np.where(sig, "clusters", "no evidence of clustering")], axis=-1),
        hovertemplate=("<b>%{customdata[0]}</b><br>Moran's I = %{x:.2f} · p = %{customdata[1]} "
                       "(%{customdata[3]})<br>%{customdata[2]:,} citations<extra></extra>"),
    ))
    fig.add_vline(x=0, line=dict(color=theme.AXIS, width=1.5))
    fig.update_layout(height=60 + 19 * len(d), xaxis=dict(title="Moran's I (spatial autocorrelation)", zeroline=False),
                      yaxis=dict(showgrid=False, fixedrange=True), margin=dict(l=8, r=8, t=8, b=8), bargap=0.3)
    return fig


def _cluster_note(cm, gi, gp, lisa_rate, level):
    word = "areas" if level == "area" else "neighborhoods"
    kids = []
    if gi == gi:
        verdict = "do cluster" if gp < 0.05 else "do not significantly cluster"
        kids += ["Overall violation rates ", html.B(verdict), f" across {word} (Moran's I = {gi:.2f}, p = {gp:.3f}). "]
    hot = lisa_rate[lisa_rate.lisa_class == "Hot spot"]
    if len(hot):
        names = data.units(level).set_index("unit").loc[hot.unit, "name"].tolist()
        kids += ["Local hot spot: ", html.B(", ".join(names[:8]) + ("\u2026" if len(names) > 8 else "")), ". "]
    sig = cm[(cm.p < 0.05) & (cm.moran_i > 0)]
    if len(sig):
        kids += [html.B(f"{len(sig)} of {len(cm)}"), " violation types cluster significantly; strongest: ",
                 html.B(", ".join(sig.violation_category.head(3))), "."]
    return kids


def _dumbbell(cats_unit: pd.DataFrame, unit_word: str, dark=None):
    sig = cats_unit[cats_unit.z.abs() >= 2]
    top = pd.concat([sig[sig.z > 0].nlargest(5, "z"), sig[sig.z < 0].nsmallest(2, "z")])
    if top.empty:
        return html.Div("No violation type differs significantly from the city mix.", className="hint")
    top = top.sort_values("lq")
    fig = go.Figure()
    for _, row in top.iterrows():
        fig.add_trace(go.Scatter(x=[row.city_share * 100, row.share * 100], y=[_short(row.violation_category, 30)] * 2,
                                 mode="lines", line=dict(color=theme.AXIS, width=2), hoverinfo="skip", showlegend=False))
    y = [_short(c, 30) for c in top.violation_category]
    fig.add_trace(go.Scatter(x=top.city_share * 100, y=y, mode="markers", name="City",
                             marker=dict(size=10, color=theme.MUTED, line=dict(color=theme.SURFACE, width=2)),
                             hovertemplate="City-wide: %{x:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=top.share * 100, y=y, mode="markers", name=f"This {unit_word}",
                             marker=dict(size=11, color=theme.SERIES[0], line=dict(color=theme.SURFACE, width=2)),
                             customdata=np.stack([top.lq.round(2), top.c], axis=-1),
                             hovertemplate="This " + unit_word + ": %{x:.1f}% (LQ %{customdata[0]}, "
                                           "%{customdata[1]:,} citations)<extra></extra>"))
    fig.update_layout(height=40 + 30 * len(top), margin=dict(l=4, r=8, t=28, b=4),
                      xaxis=dict(title=None, ticksuffix="%", rangemode="tozero"), yaxis=dict(showgrid=False),
                      legend=dict(y=1.0, yanchor="bottom"))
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


def _severity_bar(sev: pd.Series, dark=None):
    total = sev.sum()
    if not total:
        return html.Div()
    fig = go.Figure()
    for s in theme.SEVERITIES:
        fig.add_trace(go.Bar(x=[sev[s] / total * 100], y=[""], orientation="h", name=s.title(),
                             marker=dict(color=theme.SEVERITY_COLORS[s], line=dict(color=theme.SURFACE, width=2)),
                             hovertemplate=f"{s.title()}: %{{x:.1f}}% ({int(sev[s]):,})<extra></extra>"))
    fig.update_layout(barmode="stack", height=74, margin=dict(l=4, r=4, t=24, b=4), showlegend=True,
                      xaxis=dict(visible=False, range=[0, 100]), yaxis=dict(visible=False),
                      legend=dict(y=1.0, yanchor="bottom", traceorder="normal", font=dict(size=11)))
    return dcc.Graph(figure=theme.themed(fig, dark), config={"displayModeBar": False})


def _profile(level, f, r, m, cats, selected, dark=None, lisa_class=None):
    unit_word = "area" if level == "area" else "neighborhood"
    if selected is None or selected not in set(r.unit):
        ok = r[r.sufficient]
        sev = data.unit_severity(level, f)
        return [
            html.Div("Citywide", className="profile-kicker"),
            html.Div("City of Pittsburgh", className="profile-name"),
            html.Div(f"{len(r)} {unit_word}s", className="profile-area"),
            html.Div([html.Span(f"{m:.2f}", className="bignum"), html.Span(_rate_label(f), className="bignum-unit")]),
            html.Div(className="mini-stats", children=[
                stat("Inspections", fmt_int(r.inspections.sum())),
                stat(f"{unit_word.title()}s rated", f"{len(ok)} of {len(r)}"),
                stat("Above city", f"{(ok.flag == 'Above city').sum()}", "outside 95% limits"),
                stat("Below city", f"{(ok.flag == 'Below city').sum()}", "outside 95% limits"),
            ]),
            html.Div("Severity mix", className="subhead"),
            _severity_bar(sev, dark),
            html.P(f"Select a {unit_word} on the map, or search for one, to see how it compares with the city, "
                   "which violation types stand out and how it has changed over time.",
                   className="hint", style={"marginTop": "12px"}),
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
                               title="Local Moran's I on the violation rate, p < 0.05"))
    kids.append(html.Div(chips, className="chips"))

    if row.inspections == 0:
        kids.append(html.Div("No inspections of city-assigned facilities match these filters.", className="hint"))
        return kids

    diff = (row.smoothed / m - 1) * 100 if m else 0
    sign = "+" if diff >= 0 else "\u2212"
    kids += [
        html.Div([html.Span(f"{row.smoothed:.2f}", className="bignum"),
                  html.Span(_rate_label(f), className="bignum-unit")]),
        html.Div(f"{sign}{abs(diff):.0f}% vs. city ({m:.2f}) \u00b7 raw {row.rate:.2f}, "
                 f"95% CI {row.ci_lo:.2f}\u2013{row.ci_hi:.2f}", className="compare-line"),
        html.Div(className="mini-stats", children=[
            stat("Inspections", fmt_int(row.inspections)),
            stat("Facilities", fmt_int(len(data.unit_facilities(level, selected)))),
            stat("High-severity", f"{row.high_pct:.0f}%", "of inspections"),
            stat("Repeat violations", f"{row.repeat_pct:.0f}%" if row.repeat_pct == row.repeat_pct else "\u2013",
                 "cited again next visit"),
        ]),
    ]
    if not row.sufficient:
        kids.append(html.Div(f"Fewer than {data.MIN_INSPECTIONS} inspections: treat these numbers as indicative only.",
                             className="hint"))
    kids += [html.Div("Violation types that stand out", className="subhead"),
             html.Div("Share of violations here vs. city-wide; significant differences only", className="hint"),
             _dumbbell(cats[cats.unit == selected], unit_word, dark),
             html.Div("Trend", className="subhead"),
             html.Div("Shaded band marks the selected years", className="hint"),
             _trend(level, f, selected, unit_word, dark)]
    groups = data.unit_groups(level, f, selected).head(5)
    if len(groups):
        kids += [html.Div("Facility mix", className="subhead"),
                 html.Table(className="mini-table", children=[
                     html.Thead(html.Tr([html.Th("Group"), html.Th("Inspections", className="r"),
                                         html.Th("Rate", className="r")])),
                     html.Tbody([html.Tr([html.Td(g), html.Td(fmt_int(x.inspections), className="r"),
                                          html.Td(f"{x.rate:.2f}", className="r")])
                                 for g, x in groups.iterrows()])])]
    return kids


def _table(level, r, f):
    d = r.sort_values(["rank", "inspections"], ascending=[True, False], na_position="last").copy()
    d["ci"] = np.where(d.inspections > 0, d.ci_lo.round(2).astype(str) + "–" + d.ci_hi.round(2).astype(str), "")
    cols = [{"name": "#", "id": "rank", "type": "numeric"},
            {"name": "Area" if level == "area" else "Neighborhood", "id": "name"}]
    if level == "neighborhood":
        cols.append({"name": "Area", "id": "area"})
    cols += [{"name": "Inspections", "id": "inspections", "type": "numeric", "format": {"specifier": ","}},
             {"name": "Rate", "id": "smoothed", "type": "numeric", "format": {"specifier": ".2f"}},
             {"name": "95% CI", "id": "ci"},
             {"name": "High sev.", "id": "high_pct", "type": "numeric", "format": {"specifier": ".0f"}},
             {"name": "Vs. city", "id": "flag"}]
    out = d[["unit", "rank", "name", "area", "inspections", "smoothed", "rate", "ci", "high_pct", "flag"]]
    out = out.replace({np.nan: None})
    return out.to_dict("records"), cols


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------
@callback(
    Output("q3-level", "value"), Output("q3-compare", "value"),
    Output("q3-search", "options"), Output("q3-compare", "options"), Output("q3-search", "placeholder"),
    Input("q3-level", "value"), Input("q3-quick", "n_clicks"),
)
def _level_controls(level, _quick):
    comp = []
    if ctx.triggered_id == "q3-quick":
        level, comp = "area", ["Downtown", "Oakland"]
    u = data.units(level).sort_values("name")
    search = [{"label": n if level == "area" else f"{n}  ·  {a}", "value": k, "search": f"{n} {a}"}
              for k, n, a in zip(u.unit, u.name, u.area)]
    compare = [{"label": n, "value": k} for k, n in zip(u.unit, u.name)]
    return level, comp, search, compare, "Search an area\u2026" if level == "area" else "Search a neighborhood\u2026"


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


def _playback(level, f, mode, category, hotvar, selected, dark):
    lo, hi = f.years if f.years[1] > f.years[0] else data.year_bounds()
    u = data.units(level).set_index("unit")
    locs = u.index.tolist()
    frames = []
    for y in range(lo, hi + 1):
        fy = dataclasses.replace(f, years=(y, y))
        r, m = data.unit_rates(level, fy)
        r = r.set_index("unit").reindex(locs)
        ok = r.sufficient.fillna(False).astype(bool)
        n = r.inspections.fillna(0).astype(int)
        if mode == "category":
            cats = data.unit_categories(level, fy)
            c = cats[cats.violation_category == category].set_index("unit").reindex(locs)
            val = np.clip(np.log2(c.lq.replace(0, np.nan).fillna(2 ** -LQ_CLIP)), -LQ_CLIP, LQ_CLIP)
            city = float(c.city_share.dropna().iloc[0] * 100) if c.city_share.notna().any() else np.nan
            detail = [f"{_fmt(sh * 100, '.1f')}% of violations vs {_fmt(city, '.1f')}% city-wide"
                      for sh in c.share]
        elif mode == "hotspots":
            lisa = data.lisa_rates(level, fy)[0] if hotvar == HOT_RATE else data.lisa_category(level, fy, hotvar)[0]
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
        bar = dict(title=dict(text="vs city share", side="top"), tickvals=[-1.5, -1, 0, 1, 1.5],
                   ticktext=["0.35\u00d7", "0.5\u00d7", "same", "2\u00d7", "2.8\u00d7"])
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
    Input("q3-hotvar", "value"), Input("q3-selected", "data"), Input("theme", "data"),
    State("q3-playing", "data"), prevent_initial_call=True,
)
def _play(_n, _end, years, routine, severity, groups, level, mode, category, hotvar, selected, dark, playing):
    stop = (None, None, False, True, PLAY_LABEL, no_update, {"display": "none"}, "", "")
    if ctx.triggered_id != "q3-play":
        # playback finished, or a control changed mid-playback: hand the map back to _render
        return (no_update, *stop) if playing else (no_update,) * 10
    if playing:
        return (no_update, *stop)
    f = data.Filters.from_inputs(years, routine, severity, groups)
    fig, frames = _playback(level, f, mode, category, hotvar or HOT_RATE, selected, dark)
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
    Input("q3-funnel", "clickData"), Input("q3-heatmap", "clickData"), Input("q3-level", "value"),
    State("q3-table", "derived_viewport_data"), State("q3-selected", "data"),
)
def _select(map_click, search, cell, funnel_click, heat_click, level, viewport, current):
    trig = ctx.triggered_id
    if trig is None or trig == "q3-level":
        return None, None
    unit = current
    if trig == "q3-search":
        unit = search
    elif trig == "q3-map" and map_click:
        pt = map_click["points"][0]
        if "location" in pt:
            unit = pt["location"]
    elif trig == "q3-table" and cell and viewport:
        unit = viewport[cell["row"]]["unit"]
    elif trig == "q3-funnel" and funnel_click:
        cd = funnel_click["points"][0].get("customdata")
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
    return unit, unit


@callback(
    Output("q3-kpis", "children"), Output("q3-map", "figure"), Output("q3-map-note", "children"),
    Output("q3-profile", "children"), Output("q3-funnel", "figure"), Output("q3-table", "data"),
    Output("q3-table", "columns"), Output("q3-table", "style_data_conditional"), Output("q3-heatmap", "figure"),
    Output("q3-moran", "figure"), Output("q3-cluster-note", "children"),
    *FILTER_INPUTS, Input("q3-level", "value"), Input("q3-mode", "value"), Input("q3-category", "value"),
    Input("q3-hotvar", "value"), Input("q3-points", "value"), Input("q3-selected", "data"), Input("theme", "data"),
    Input("q3-playing", "data"),
)
def _render(years, routine, severity, groups, level, mode, category, hotvar, points, selected, dark, playing):
    try:
        f = data.Filters.from_inputs(years, routine, severity, groups)
        r, m = data.unit_rates(level, f)
        cats = data.unit_categories(level, f)
    except DataUnavailable as e:
        msg = html.Div(str(e), className="card empty")
        empty = theme.themed(_empty_fig(str(e)), dark)
        return [msg], empty, "", [], empty, [], [], [], empty, empty, ""

    unit_word = "area" if level == "area" else "neighborhood"
    ok = r[r.sufficient]
    if len(ok):
        hi_row, lo_row = ok.loc[ok.smoothed.idxmax()], ok.loc[ok.smoothed.idxmin()]
        kpis = [
            stat("City rate", f"{m:.2f}", _rate_label(f)),
            stat("Highest", hi_row["name"], f"{hi_row.smoothed:.2f} per inspection"),
            stat("Lowest", lo_row["name"], f"{lo_row.smoothed:.2f} per inspection"),
            stat("Highest vs. lowest", f"{hi_row.smoothed / lo_row.smoothed:.1f}\u00d7" if lo_row.smoothed else "\u2013",
                 f"{(ok.flag != 'Within range').sum()} of {len(ok)} differ beyond chance"),
            stat(f"{unit_word.title()}s rated", f"{len(ok)} of {len(r)}",
                 f"{data.MIN_INSPECTIONS}+ inspections needed"),
        ]
    else:
        kpis = [stat("City rate", f"{m:.2f}" if m else "\u2013", _rate_label(f)),
                stat("Not enough data", "\u2013", "Widen the filters")]

    fig_map = _map_figure(level, f, r, m, mode, category, cats, selected, bool(points), hotvar or HOT_RATE)
    lisa_rate, gi, gp = data.lisa_rates(level, f)
    lisa_sel = lisa_rate.loc[lisa_rate.unit == selected, "lisa_class"]
    if mode == "hotspots":
        what = "overall violation rate" if (hotvar or HOT_RATE) == HOT_RATE else f"share of {hotvar}"
        note = html.Div([
            f"Local clusters of the {what} (LISA, p < 0.05).",
            html.Div(className="legend-swatches", children=[
                html.Span([html.Span(className="sw", style={"background": theme.c(LISA_COLORS[k], dark)}), k])
                for k in data.LISA_CLASSES] + [
                html.Span([html.Span(className="sw", style={"background": theme.c(theme.NO_DATA, dark)}),
                           "Insufficient data"])]),
        ])
    elif mode == "category":
        note = (f"Share of violations that are \u201c{category}\u201d, relative to the city-wide share. "
                f"Grey: fewer than {data.MIN_INSPECTIONS} inspections.")
    elif mode == "high":
        note = (f"Share of inspections with at least one high-severity violation. "
                f"Grey: fewer than {data.MIN_INSPECTIONS} inspections.")
    else:
        note = (f"Smoothed {_rate_label(f)}. Grey: fewer than {data.MIN_INSPECTIONS} inspections. "
                "Scroll to zoom; select a neighborhood for its profile.")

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

    cm = data.category_moran(level, f)
    T = lambda fig: theme.themed(fig, dark)  # noqa: E731
    if playing:   # the playback callback owns the map and its note
        fig_map, note = no_update, no_update
    else:
        fig_map = T(fig_map)
    return (kpis, fig_map, note,
            _profile(level, f, r, m, cats, selected, dark, lisa_sel.iloc[0] if len(lisa_sel) else None),
            T(_funnel_figure(r, m, selected, f)), rows, cols, style, T(_heatmap_figure(level, r, cats, selected)),
            T(_moran_figure(cm)), _cluster_note(cm, gi, gp, lisa_rate, level))


@callback(Output("q3-compare-out", "children"), *FILTER_INPUTS, Input("q3-compare", "value"),
          Input("theme", "data"), State("q3-level", "value"))
def _compare(years, routine, severity, groups, chosen, dark, level):
    chosen = (chosen or [])[:3]
    if len(chosen) < 2:
        return html.Div("Choose two or three to compare, or try the Downtown vs. Oakland shortcut.", className="hint")
    try:
        f = data.Filters.from_inputs(years, routine, severity, groups)
        r, m = data.unit_rates(level, f)
        cats = data.unit_categories(level, f)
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
            stat("Smoothed rate", f"{row.smoothed:.2f}" if row.inspections else "\u2013",
                 f"{fmt_int(row.inspections)} inspections \u00b7 {row.high_pct:.0f}% high-severity"
                 if row.inspections else "No inspections in these filters"),
            html.Div(_flag_chip(row.flag), style={"marginTop": "8px"}),
        ]))

    c = cats[cats.unit.isin(chosen)]
    wide = c.pivot(index="violation_category", columns="unit", values="share").reindex(columns=chosen).fillna(0)
    city = c.groupby("violation_category").city_share.first()
    top = (wide.max(axis=1) - wide.min(axis=1)).nlargest(10).index[::-1]
    fig = go.Figure()
    for i, u in enumerate(chosen):
        sub = c[c.unit == u].set_index("violation_category").reindex(top)
        fig.add_trace(go.Bar(
            y=[_short(t, 34) for t in top], x=wide.loc[top, u] * 100, orientation="h", name=r.loc[u, "name"],
            marker=dict(color=theme.SERIES[i], line=dict(color=theme.SURFACE, width=1)),
            customdata=np.stack([sub.c.fillna(0).astype(int), sub.lq.round(2), sub.z.round(1)], axis=-1),
            hovertemplate=(f"<b>{r.loc[u, 'name']}</b><br>%{{x:.1f}}% of violations · LQ %{{customdata[1]}} "
                           "(z = %{customdata[2]})<br>%{customdata[0]:,} citations<extra></extra>"),
        ))
    fig.add_trace(go.Scatter(y=[_short(t, 34) for t in top], x=city.reindex(top) * 100, mode="markers", name="City-wide",
                             marker=dict(symbol="line-ns", size=16, line=dict(color=theme.INK_2, width=2.5)),
                             hovertemplate="City-wide: %{x:.1f}%<extra></extra>"))
    fig.update_layout(barmode="group", height=110 + 34 * len(top) * (0.6 + 0.25 * len(chosen)), bargap=0.3,
                      bargroupgap=0.08, xaxis=dict(ticksuffix="%", title="Share of violations"),
                      yaxis=dict(showgrid=False), margin=dict(l=8, r=8, t=36, b=8))
    return html.Div([
        html.Div(cards, className="grid grid-3" if len(chosen) == 3 else "grid grid-2"),
        dcc.Graph(figure=theme.themed(fig, dark), config=theme.GRAPH_CONFIG),
    ])

