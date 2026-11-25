"""Pittsburgh Food Safety dashboard (multi-page Dash app).

Run from the repo root:
    python -m dashboard.app            # http://127.0.0.1:8050
Set DASH_DEBUG=1 for hot reload during local development only.
"""
from __future__ import annotations

import logging
import os

import dash
from dash import ALL, Dash, Input, Output, State, dcc, html

from dashboard import theme  # noqa: F401  (registers the Plotly template)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = Dash(
    "dashboard",  # package name (not __name__) so pages/assets resolve however the app is launched
    use_pages=True,
    pages_folder=os.path.join(os.path.dirname(__file__), "pages"),
    title="Pittsburgh Food Safety",
    external_stylesheets=["https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"],
    suppress_callback_exceptions=True,
)
server = app.server  # for gunicorn / hosting

NAV = [("Overview", "/"), ("Violations", "/q1"), ("Facility types", "/q2"), ("Neighborhoods", "/q3"),
       ("Methods", "/methods")]

app.layout = html.Div(className="shell", children=[
    dcc.Location(id="url"),
    html.Header(className="topbar", children=html.Div(className="topbar-inner", children=[
        dcc.Link(href="/", className="brand", children=[
            html.Span("PF", className="brand-mark", **{"aria-hidden": "true"}),
            html.Span(className="brand-text", children=[
                html.Span("Pittsburgh Food Safety", className="brand-title"),
                html.Span("Allegheny County inspections", className="brand-sub"),
            ]),
        ]),
        html.Nav(className="nav", children=[
            dcc.Link(label, href=href, className="nav-link", id={"type": "nav", "href": href}) for label, href in NAV]),
        html.Div(className="topbar-actions", children=[
            html.Button([html.Span(className="icon icon-moon"), html.Span(className="icon icon-sun")],
                        id="theme-toggle", className="btn btn-ghost btn-icon theme-toggle", n_clicks=0,
                        title="Toggle dark mode", **{"aria-label": "Toggle dark mode"}),
        ]),
    ])),
    # "light" | "dark"; persisted per browser. Figure callbacks take Input("theme", "data").
    dcc.Store(id="theme", storage_type="local"),
    html.Main(className="content", children=[dash.page_container]),
    html.Footer(className="footer", children=[
        html.Span(["Data: Allegheny County Health Department and City of Pittsburgh, via ",
                   html.A("WPRDC", href="https://data.wprdc.org", target="_blank", rel="noopener"), "."]),
        html.Span(["Group 7 · Data Engineering · ", dcc.Link("Methods and definitions", href="/methods")]),
    ]),
])

@app.callback(Output({"type": "nav", "href": ALL}, "className"), Input("url", "pathname"))
def _active_nav(path):
    return ["nav-link active" if href == (path or "/") else "nav-link" for _, href in NAV]


# Theme: first visit follows the OS setting, the toggle flips and remembers it.
app.clientside_callback(
    """
    function(n, current) {
        const trig = (dash_clientside.callback_context.triggered[0] || {}).prop_id || "";
        let t = current;
        if (trig.startsWith("theme-toggle") && n) {
            t = current === "dark" ? "light" : "dark";
        } else if (!t) {
            t = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
        }
        document.documentElement.dataset.theme = t;
        return t;
    }
    """,
    Output("theme", "data"), Input("theme-toggle", "n_clicks"), State("theme", "data"),
)


if __name__ == "__main__":
    debug = os.getenv("DASH_DEBUG") == "1"
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8050")), debug=debug)
