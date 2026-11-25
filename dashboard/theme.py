"""Colors, fonts and the shared Plotly template.

Values follow the validated reference palette (dataviz skill, references/palette.md).
Color by job: sequential = one hue light->dark; diverging = blue <-> gray <-> red;
categorical = fixed slot order, never cycled; severity = ordinal blue ramp.
"""
import plotly.graph_objects as go
import plotly.io as pio

FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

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
    )
)
pio.templates.default = "pgh"

GRAPH_CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
                "toImageButtonOptions": {"scale": 2}}
