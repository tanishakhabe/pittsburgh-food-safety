"""Colors, fonts and the shared Plotly template.

Values follow the validated reference palette (dataviz skill, references/palette.md).
Color by job: sequential = one hue light->dark; diverging = blue <-> gray <-> red;
categorical = fixed slot order, never cycled; severity = ordinal blue ramp.
"""
import plotly.graph_objects as go
import plotly.io as pio

FONT = '"Inter", system-ui, -apple-system, "Segoe UI", sans-serif'

SURFACE = "#fcfcfb"
PAGE = "#f9f9f7"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
NO_DATA = "#dcdbd5"

# Categorical (light mode), fixed order. Choropleths/scatters: max 3 slots.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

# Sequential blue ramp, 100 -> 700
BLUE = {100: "#cde2fb", 150: "#b7d3f6", 200: "#9ec5f4", 250: "#86b6ef", 300: "#6da7ec", 350: "#5598e7",
        400: "#3987e5", 450: "#2a78d6", 500: "#256abf", 550: "#1c5cab", 600: "#184f95", 650: "#104281",
        700: "#0d366b"}
SEQUENTIAL = [[0.0, BLUE[100]], [0.25, BLUE[250]], [0.5, BLUE[400]], [0.75, BLUE[550]], [1.0, BLUE[700]]]

# Diverging: under-represented (blue) <-> city average (gray) <-> over-represented (red)
DIV_NEUTRAL = "#f0efec"
DIVERGING = [[0.0, BLUE[650]], [0.25, BLUE[300]], [0.5, DIV_NEUTRAL], [0.75, "#ee8f8b"], [1.0, "#b42f2f"]]
ABOVE = "#c23b3b"   # significantly above city (diverging red arm)
BELOW = BLUE[600]   # significantly below city (diverging blue arm)
WITHIN = "#b9b8b0"

# Severity is ordinal -> one hue, ordered steps (unknown stays neutral)
SEVERITY_COLORS = {"low": BLUE[250], "medium": BLUE[450], "high": BLUE[650], "unknown": NO_DATA}
SEVERITIES = ["high", "medium", "low", "unknown"]

HIGHLIGHT = SERIES[1]  # selected item accent (orange)

pio.templates["pgh"] = go.layout.Template(
    layout=dict(
        font=dict(family=FONT, size=12, color=INK_2),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=SERIES,
        margin=dict(l=8, r=8, t=8, b=8),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=GRID, font=dict(family=FONT, size=12, color=INK)),
        xaxis=dict(gridcolor=GRID, linecolor=AXIS, zerolinecolor=AXIS, tickcolor=AXIS,
                   tickfont=dict(color=MUTED), title=dict(font=dict(color=INK_2)), automargin=True),
        yaxis=dict(gridcolor=GRID, linecolor=AXIS, zerolinecolor=AXIS, tickcolor=AXIS,
                   tickfont=dict(color=MUTED), title=dict(font=dict(color=INK_2)), automargin=True),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                    font=dict(color=INK_2), bgcolor="rgba(0,0,0,0)"),
        bargap=0.25,
        modebar=dict(bgcolor="rgba(0,0,0,0)", color=AXIS, activecolor=INK_2),
    )
)
pio.templates.default = "pgh"

# No "save as PNG" button: the dashboard never downloads files.
GRAPH_CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["toImage", "lasso2d", "select2d", "autoScale2d"]}


# ---------------------------------------------------------------------------
# Dark mode: a "selected" dark palette (reference palette dark column), applied by
# remapping every light-mode color in a finished figure in one pass. Chart code is
# written once against the light constants above; call themed(fig, dark) on output.
# ---------------------------------------------------------------------------
import re  # noqa: E402

LIGHT_TO_DARK = {
    SURFACE: "#1a1a19", PAGE: "#0d0d0d", INK: "#f0efec", INK_2: "#c3c2b7", GRID: "#2c2c2a", AXIS: "#383835",
    NO_DATA: "#4a4a46", DIV_NEUTRAL: "#2e2e2c", WITHIN: "#6d6c66", ABOVE: "#e66767",
    # categorical slots -> dark steps
    "#2a78d6": "#3987e5", "#eb6834": "#d95926", "#1baf7a": "#199e70", "#eda100": "#c98500",
    "#e87ba4": "#d55181", "#008300": "#0ca30c", "#6250d6": "#9085e9", "#e34948": "#e66767",
    # sequential blue reversed so "more" always contrasts with the surface
    **{BLUE[k]: BLUE[800 - k] for k in BLUE if k not in (400, 450)},
    "#3987e5": "#2a78d6",
    # diverging red arm, highlight fill and map basemap
    "#ee8f8b": "#a8423f", "#fde3d6": "#5a2a14", "#8f3410": "#f6b08f", "#b42f2f": "#f08a87", "#fdf0ea": "#3a2a22", "#e6effb": "#1d2a3c",
    "rgba(252,252,251,0.9)": "rgba(26,26,25,0.9)", "carto-positron": "carto-darkmatter",
}
_DARK_RE = re.compile("|".join(re.escape(k) for k in sorted(LIGHT_TO_DARK, key=len, reverse=True)), re.IGNORECASE)
_DARK_LOOKUP = {k.lower(): v for k, v in LIGHT_TO_DARK.items()}


def is_dark(theme_value) -> bool:
    return theme_value == "dark"


def themed(fig: go.Figure, dark) -> go.Figure:
    """Return the figure unchanged in light mode, or with every palette color swapped for its dark step."""
    if not is_dark(dark):
        return fig
    js = _DARK_RE.sub(lambda m: _DARK_LOOKUP[m.group(0).lower()], fig.to_json())
    return pio.from_json(js)


def c(color: str, dark) -> str:
    """Single color lookup for non-figure styling (e.g. DataTable conditional styles)."""
    return LIGHT_TO_DARK.get(color, color) if is_dark(dark) else color
