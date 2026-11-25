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
    suppress_callback_exceptions=True,
)
server = app.server  # for gunicorn / hosting

NAV = [("Overview", "/"), ("Q1 · Violations", "/q1"), ("Q2 · Facility types", "/q2"), ("Q3 · Neighborhoods", "/q3")]

app.layout = html.Div(className="shell", children=[
    dcc.Location(id="url"),
    html.Header(className="topbar", children=[
        html.Div(className="brand", children=[
            html.Span("Pittsburgh Food Safety", className="brand-title"),
            html.Span("Allegheny County inspections 2014–2025 · Group 7", className="brand-sub"),
        ]),
        html.Nav(className="nav", children=[
            *[dcc.Link(label, href=href, className="nav-link", id={"type": "nav", "href": href}) for label, href in NAV],
            html.Button("◐", id="theme-toggle", className="btn theme-toggle", n_clicks=0,
                        title="Switch light / dark theme", **{"aria-label": "Switch light or dark theme"}),
        ]),
    ]),
    # "light" | "dark"; persisted per browser. Figure callbacks take Input("theme", "data").
    dcc.Store(id="theme", storage_type="local"),
    html.Main(className="content", children=[dash.page_container]),
    html.Footer(className="footer", children=[
        "Data: Allegheny County Health Department & City of Pittsburgh via WPRDC. ",
        "Counts use cited violations (rating V) from the cleaned staging tables.",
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
