# Dashboard Plan: Foundation (Q1–Q3) and the Q3 Neighborhood Explorer

Status: **P0 foundation + Q3 complete** on branch `dashboard-foundation`: serving layer, Dash shell with
light/dark theme, Overview, the full Q3 explorer (rate / high-severity / violation-type / hot-spot map modes,
search, profile, compare, funnel, inspection-frequency scatter, ranking, violation-type heatmap with share or
per-inspection measure, Moran's I by violation type, FDR-corrected significance throughout, year playback,
filter-aware facility points with a violations tooltip and a click-through facility card, a facility-mix
(indirect standardization) switch, and Q3a–c answer sections computed from the filters), the full Q1 page (§3.1), and Q2 rate/category/severity dashboard. Rebuild the serving
schema after updating Q2 SQL before running the dashboard. Owners for Q3: Luke and Ryan.

Implementation notes that differ from the draft below:
- Funnel limits and CIs use the **per-inspection dispersion index** (variance ÷ mean of violations per inspection,
  ≈3.3 for routine inspections) instead of plain Poisson. Plain Poisson flagged 54 of 75 neighborhoods; Spiegelhalter's
  between-unit φ (≈23) hid real differences. The dispersion index is the defensible middle: 37 of 75 flagged.
- Smoothing, LQ and z-scores are computed in the app from small serving marts, so they follow every filter.
- Moran's I / LISA are implemented directly in numpy (`dashboard/data.py`) with 999-permutation inference
  instead of PySAL, to avoid the geopandas dependency. Contiguity comes from PostGIS (`ST_DWithin` 0.0002°,
  exported to `dashboard/assets/adjacency.json` by the serving build).
- **Multiple testing:** every family of tests is corrected with the Benjamini–Hochberg false discovery rate
  (q < 0.05): heatmap / profile / compare cells (family = all cells of units with ≥ 30 inspections), Moran's I
  across the 33 types, and LISA across the units on the map. Permutations raised from 999 to 9,999 (vectorized),
  because with 999 the p-value floor of 0.001 sits above the strictest BH threshold for 75 tests.
- **Two violation-type measures** (page-level "Violation types as" control, drives map, heatmap, Moran's I, hot
  spots, profile, compare and playback): *share of violations* (LQ, the mix) or *per inspection* (EB-smoothed
  citations per inspection for each type, rate ratio to the city, tested with the overall dispersion index).
- **Inspection frequency:** inspections per facility-year (a facility counts in a year if it had any inspection),
  from a cached aggregate of `serving.fact_inspection`. Shown in the profile, table, compare cards and a
  frequency-vs-rate scatter with Spearman ρ.
- First findings (routine inspections, 2014–2025, neighborhoods, FDR-corrected):
  - Overall rates do **not** cluster city-wide (I = 0.10, p = 0.15). The earlier "hot spot around Oakland and
    Squirrel Hill" does **not** survive FDR correction: 11 neighborhoods had p < 0.05 uncorrected (the Oakland
    neighborhoods, both Squirrel Hills, Point Breeze, …), but only Allegheny West remains (a high-among-low
    outlier, q = 0.015).
  - Violation types do cluster: **10 of 33** on share of violations (strongest: demonstration of knowledge,
    cooling food, cold holding temperatures) and **14 of 33** per inspection (strongest: hot holding
    temperatures, demonstration of knowledge, cooling food). At area level (15 units) none survive.
  - Heatmap: 175 of 2,475 cells differ significantly from the city mix (415 under the old |z| ≥ 2 rule); 67 cells
    differ significantly per inspection.
  - Inspection frequency hardly varies (0.68–1.19 routine inspections per facility-year, city 0.90) and is unrelated
    to the rate (Spearman ρ = −0.06, p = 0.63), so rate differences are not an artifact of inspection frequency.
- Dark mode remaps every light palette color in finished figures (`theme.themed`); pages build figures in
  callbacks with `Input("theme", "data")`.

---

## 0. What the data looks like today (checked against `staging.*`)

| Fact | Value | Why it matters |
|---|---|---|
| Cleaned tables | `staging.facilities` 32,195 · `staging.inspections` 124,484 · `staging.violations` 404,516 · `staging.neighborhoods` 90 | Dashboard reads only cleaned data (via `serving`, see §2). Never `raw`. |
| Which RDS instance | The one in `.env.example` (`group7-food-safety…`). The `de-group7-postgres…` endpoint has **no** staging tables. | Everyone's `.env` must point at the former. |
| Date range | 2014-01-02 → 2025-07-31 | Year slider bounds. |
| Violation categories | 33 (`violation_category`) | Small enough for a full neighborhood × category heatmap. |
| `rating` | `V` 401,154 rows · `N` 3,362 rows | **Open question:** what `N` means. Plan: count only `V` as violations until confirmed. |
| Severity | low 67% · medium 17.5% · high 10% · unknown 5.6% | Severity filter + "high-severity rate" metric. |
| Facilities in a city neighborhood | 11,030 of 29,857 with coordinates | Q3 is **City of Pittsburgh only**. Q1/Q2 can stay county-wide. |
| Thin neighborhoods | e.g. Chartiers City, Bon Air, St. Clair: 0 inspections. Arlington Heights: 5 | Raw rates there are noise. Needs smoothing + a minimum-sample rule (§4.2). |
| Nonprofit status | **No column in the 2014–2025 files.** The WPRDC 2025-present inspections file has `nonprofit` (Yes/No); `serving/fetch_nonprofit.py` matches it to legacy facilities by name, address and opening date (5,323 facilities, 855 nonprofit). Fee-exempt categories cover only 26 inspected facilities, too few to use | Q1d (§3.1). |
| Permit status | `inspections.placard` (Inspected & Permitted, Permit denied, Consumer Alert, Ordered To Close, Closure/…) + `facilities.status_code`. WPRDC documents status 1 = active and 7 = out of business only: it is the facility's *current operational* status, not its permit status | Q1c (§3.1). |
| Facility types | ~70 raw facility-category values, with chain/non-chain, liquor/no-liquor variants and an encoding glitch (`Mobile � Tier I`) | Q2 maps these to facility types (bar, restaurant, café/bakery, grocery, mobile, institutional, …) in `category_group`. |
| Inspection purpose | Initial 69.6k, Reinspection 17.6k, COVID-19 ~10k, Complaint 5.3k, … | Complaint inspections and reinspections inflate violation counts. Rates should default to **routine inspections only** (§4.2). |
| Polygon size | 24,718 vertices total | Simplify once for the browser (§2.3). |

---

## 1. Architecture

```
 staging.* (cleaned, notebook)          Postgres (RDS)
        │
        ▼  serving/*.sql + serving/build_serving.py   (run after the notebook)
 serving.*  (analysis-ready tables: shared dims/facts + one mart per research question)
        │
        ▼  read-only SQL, server side only
 dashboard/  (Plotly Dash, multi-page: Overview · Q1 · Q2 · Q3)
        │
        ▼  HTML/JSON of aggregates only
 Browser
```

**Stack: Plotly Dash.**
- Everyone on the team writes Python already. Each research-question page is one Python file.
- Map hover and click are first-class (`hoverData` / `clickData` callbacks on `choropleth_map`). It uses MapLibre tiles, so no Mapbox token is needed.
- DB credentials stay on the server. The browser only ever receives aggregated numbers and simplified polygons.

Alternatives considered: Streamlit is simpler, but map click and hover interactions are clumsy. A React + MapLibre frontend would look best but would mean a JS/Python split across the team.

### 1.1 Repo layout

```
pittsburgh-food-safety/
├─ food_safety_pipeline.ipynb      # existing: raw → staging
├─ serving/
│  ├─ 00_dims_facts.sql            # shared serving layer (§2)
│  ├─ 10_q1_violations.sql
│  ├─ 20_q2_facility_types.sql
│  ├─ 30_q3_neighborhoods.sql
│  ├─ category_groups.csv          # Q2 facility-type mapping (reviewed by team)
│  └─ build_serving.py             # runs the SQL in order + Python stats (EB rates, LISA) → serving.*
├─ dashboard/
│  ├─ app.py                       # Dash app, page registry, layout shell
│  ├─ db.py                        # ONLY place that reads .env / opens connections
│  ├─ data.py                      # cached query functions (one per mart)
│  ├─ theme.py                     # colors, fonts, chart defaults
│  ├─ components/                  # kpi_card, filter_bar, ranked_table, …
│  ├─ pages/
│  │  ├─ overview.py
│  │  ├─ q1_violations.py
│  │  ├─ q2_facility_types.py
│  │  └─ q3_neighborhoods.py
│  └─ assets/
│     ├─ style.css
│     └─ neighborhoods.simplified.geojson   # public boundary data, OK to commit
├─ docs/DASHBOARD_PLAN.md
├─ .env.example                    # placeholders only
└─ requirements.txt                # + dash, plotly, sqlalchemy, esda/libpysal (Q3 stats)
```

### 1.2 Credential and security rules (non-negotiable)

1. **Credentials only in `.env`** (already git-ignored). `dashboard/db.py` is the only module that calls `os.environ`. No literals anywhere else, including notebooks, SQL files, commit messages and screenshots.
2. **Read-only at runtime.** The dashboard opens sessions with `SET default_transaction_read_only = on`. Better still, a dedicated `dashboard_ro` role with `SELECT` on `serving` only. The shared admin login should never be used by the web app. *(Needs someone with admin rights to create the role.)*
3. **No DB details reach the browser.** `debug=False` outside local dev. Callbacks catch DB exceptions and show a generic "data unavailable" message. The connection string never goes into `dcc.Store` or the page.
4. **Only aggregates leave the server.** Callbacks return summarized frames, not whole tables.
5. **Parameterized SQL only.** Search box and filter values go in as query parameters, never via string formatting.
6. **Pre-commit guard.** Add a `git-secrets`/`gitleaks` hook (or a simple grep for `PGPASSWORD=` / `rds.amazonaws.com` with a password) so nobody commits a filled-in `.env` copy.
7. Since the password was shared in chat, **rotate it** once the read-only role exists.

---

## 2. Shared serving layer (used by all three questions)

Built by `serving/build_serving.py`. It drops and rebuilds like the notebook does, and logs to `meta.load_log`.

### 2.1 Dimensions and facts

| Table | Grain | Key columns added on top of staging |
|---|---|---|
| `serving.dim_facility` | facility | `category_group` (from `category_groups.csv`), `is_chain`, `serves_liquor`, `is_fee_exempt` (nonprofit proxy), `neighborhood_id` / `neighborhood` (PostGIS `ST_Contains`, computed **once** here so the dashboard never runs spatial joins), `in_city` |
| `serving.dim_neighborhood` | neighborhood | name, `hood_no`, sector, DPW division, `area_group` (named areas for Downtown vs. Oakland comparisons, §4.4), centroid lon/lat, sq miles |
| `serving.fact_inspection` | inspection | `year`, `purpose_group` (routine / reinspection / complaint / covid / new facility / other), `is_routine`, placard and permit flags, `n_violations`, `n_high`, `n_medium`, `n_low`, joined facility keys |
| `serving.fact_violation` | violation (rating = `V`) | `violation_category`, severity, `year`, facility + neighborhood keys, `is_repeat` (same category cited at this facility's previous inspection) |

`is_repeat` is computed once here. It feeds Q1 (recurrence) and Q3 (where do repeat problems cluster).

### 2.2 Shared conventions

- **Primary rate metric for every question:** *violations per inspection* (and per *routine* inspection). This normalizes for how often a place is inspected, which all three questions need.
- **Secondary:** % of inspections with ≥1 high-severity violation, and repeat rate.
- Global filters live in every page header, with the same component and the same semantics: **year range**, **severity**, **inspection purpose (routine only: on by default)**, **facility type**.

### 2.3 Map geometry

`build_serving.py` exports `ST_SimplifyPreserveTopology(geom, 0.0001)` for the 90 neighborhoods to `dashboard/assets/neighborhoods.simplified.geojson`. The target is roughly 150–250 KB, small enough for snappy hover. Feature `id` = `neighborhood_id`.

---

## 3. Foundation for Q1 and Q2 (teammate-owned pages; shell provided)

### 3.1 Q1: Common and recurring violations; permit and nonprofit status

Mart tables (`serving/10_q1_violations.sql`): `q1_category_summary` (per type: citations by severity, routine
prevalence, facilities cited at 2+ inspections), `q1_recurrence` (per type: cited again at the next routine
inspection vs. the baseline share), `q1_placard` (facility × inspection outcome), `q1_facility_year` (facility ×
year: routine inspections and violations, group, status code, nonprofit flag, first enforcement action, and the
counts before it). Reference: `serving.ref_facility_nonprofit` from `serving/facility_nonprofit.csv`.

Page (one section per sub-question, each opening with an answer computed from the data):
- KPI row: violations, types, violations per routine inspection, % repeat citations, facilities ever given a
  Consumer Alert or closure.
- Q1a: top 15 types by citations, stacked by severity, labelled with the share of routine inspections citing it.
- Q1b: cited again at the next routine inspection vs. the baseline share (dumbbell, labelled with the ratio), and
  facilities cited at 2+ inspections (the teammate's measure, labelled with the share of facilities ever cited).
- Q1c: rate by inspection outcome (placard); rate *before* a facility's first Consumer Alert or closure vs. never
  given one; rate by current status code (the teammate's measure, relabelled active / out of business).
- Q1d: nonprofit vs. for-profit within each facility type, and the pooled → same type → same type-and-year
  rate ratios.
- Statistics: facility-clustered 95% CIs (ratio-estimator SE); Mantel–Haenszel rate ratios within facility type ×
  year with a 1,000-replicate facility bootstrap CI (`dashboard/data.py`, Q1 section).

### 3.2 Q2: Facility types

Mart tables: `serving.q2_group_summary`, `serving.q2_group_category`, `serving.q2_group_severity`.

Page:
- Rate chart: routine violations per routine inspection by `category_group`. Show routine-inspection and routine-facility counts. Highest/lowest callouts use the same minimum of 200 routine inspections as the Overview; smaller groups may be shown for context but are not ranked.
- 100% stacked bar: facility type × violation category, using each category's share of routine citations within its type. Show citation counts on hover. The dashboard displays the seven most frequent categories overall plus `Other`; the serving mart retains all categories.
- 100% stacked bar: facility type × severity, using each severity's share of routine citations within its type. Keep `Unknown` as a separate segment and show citation counts on hover.
- These are descriptive distributions; no confidence intervals or second-moment dispersion calculations are used.
- **Prerequisite:** team agrees on `category_groups.csv` (≈70 raw categories → ~10 groups, e.g. Bar/Tavern, Full-service restaurant, Limited/quick service, Bakery, Grocery & convenience, Mobile & temporary, Institutional, Processor/warehouse, Other). The current source has no distinct café category.

### 3.3 Overview (landing) page

Project question, data-source cards, headline KPIs, one teaser per research question linking to its page, and a "data notes" panel showing what was excluded and why (read from `meta.dq_log`).

---

## 4. Q3: Neighborhood Explorer (the feature page)

### 4.1 The questions the page must answer at a glance

1. Which neighborhoods have higher or lower violation rates, *after accounting for how often they're inspected*?
2. Which violation types are *over-represented* in which areas? (clustering)
3. How does a specific neighborhood (e.g. Downtown) compare with another (e.g. Oakland) and with the city?

### 4.2 Metrics: making "accounting for inspection frequency" rigorous

| Metric | Definition | Use |
|---|---|---|
| Raw rate | violations / inspections | Shown, but never alone |
| **Routine rate** (default) | violations / *routine* inspections, on routine inspections only | Complaint inspections are triggered by problems and reinspections follow failures, so including them inflates busy or troubled areas |
| **Smoothed rate** (map default) | Empirical-Bayes (gamma–Poisson) estimate that pulls low-sample neighborhoods toward the city mean in proportion to how little data they have | Stops a neighborhood with 5 inspections topping the map by chance |
| 95% interval | Poisson CI on the rate | Shown in tooltip and table |
| High-severity rate | % inspections with ≥1 high violation | Alternative map metric |
| Inspection intensity | inspections per facility per year | Context: "is this area inspected more?" |
| **Minimum-sample rule** | < 30 routine inspections in the selected filters → polygon hatched grey, "insufficient data" | Honest about thin areas (several have 0–20) |

**Funnel plot** (rate vs. number of inspections, with 95%/99.8% control limits around the city mean) is the visual proof of frequency adjustment. Points outside the funnel are significantly high or low. This is the most defensible chart on the page.

### 4.3 Geographic clustering of violation *types*

- **Location quotient (LQ)** per (neighborhood, category) = (category's share of the neighborhood's violations) ÷ (category's share citywide). LQ > 1 means over-represented. Paired with a **standardized residual / z-score** from the neighborhood × category contingency table, so only significant over-representation is highlighted.
- **Spatial autocorrelation** (precomputed in Python with `libpysal` + `esda`): global **Moran's I** per violation category ("does pest management cluster at all?") and **Local Moran's I (LISA)** classes per neighborhood (High–High hot spot, Low–Low cold spot, High–Low / Low–High outliers). Uses queen contiguity weights on the polygons.
- Output tables: `serving.q3_hood_category` (counts, LQ, z), `serving.q3_spatial_stats` (Moran's I and p-value per category), `serving.q3_lisa` (cluster class per hood × category/metric).

### 4.4 Named areas for "Downtown vs. Oakland" comparisons

`serving.dim_neighborhood.area_group` maps the 90 neighborhoods into recognizable areas, for example:
Downtown (Central Business District) · Oakland (North, Central, South, West Oakland) · South Side (Flats, Slopes) · Strip District · Lawrenceville (Lower, Central, Upper) · East End (Shadyside, East Liberty, Bloomfield, Friendship, Garfield) · Squirrel Hill (North, South) · North Side (North Shore, Allegheny Center/West, Central Northside, …) · etc.
The page can then aggregate at neighborhood **or** area level with one toggle. The mapping lives in a reviewed CSV.

### 4.5 Page layout

```
┌───────────────────────────────────────────────────────────────────────────────┐
│ Filters: [Years 2014–2025 ═══●═══]  [Severity ▾]  [Routine only ☑]  [Facility type ▾] │
├───────────────────────────────────────────────────────────────────────────────┤
│ KPIs: Neighborhoods w/ data · City rate · Highest (smoothed) · Lowest · Spread   │
├──────────────────────────────────────────────┬────────────────────────────────┤
│  🔍 Search neighborhood… (type-ahead)         │  NEIGHBORHOOD PROFILE           │
│  Map mode: (●) Violation rate                 │  (city summary until a click)    │
│            ( ) High-severity rate             │  Name · area · rank #/n         │
│            ( ) Violation type ▸ [Pest mgmt ▾] │  Rate vs city (bullet chart)     │
│            ( ) Hot spots (LISA)               │  Inspections · facilities · CI   │
│  Level: (●) Neighborhood ( ) Area             │  Top categories vs city (LQ bars)│
│                                              │  Trend by year (line, city ref)  │
│        [ choropleth map of Pittsburgh ]       │  Severity mix (stacked bar)      │
│        hover → tooltip  click → profile       │  Facility mix (bar)              │
│        ☐ show facility points                 │  [📌 Pin to compare]             │
├──────────────────────────────────────────────┴────────────────────────────────┤
│ COMPARE (when 2+ pinned): side-by-side cards, e.g. Downtown vs Oakland, with   │
│ the categories where they differ most (difference in LQ, with significance)    │
├───────────────────────────────────────────────────────────────────────────────┤
│ Funnel plot: rate vs # inspections   │  Ranked table (sortable, CI, n, flag)     │
├───────────────────────────────────────────────────────────────────────────────┤
│ Heatmap: neighborhood (rows, clustered) × violation category (cols), LQ colors │
│ Moran's I by category: "Which violation types cluster geographically?"         │
└───────────────────────────────────────────────────────────────────────────────┘
```

### 4.6 Interactions

| Action | Result |
|---|---|
| **Hover** a polygon | Tooltip: name, area, smoothed rate (and raw), 95% CI, # routine inspections, rank, top over-represented category |
| **Click** a polygon | Highlights its outline, fills the profile panel, highlights its dot in the funnel plot and its row in the table and heatmap |
| **Search** (type-ahead dropdown of 90 names + area names) | Same as clicking: selects, zooms the map to its bounds, opens the profile |
| Click a table row / funnel dot / heatmap row | Selects that neighborhood (all views are linked) |
| Click a heatmap column (category) | Switches map to "Violation type" mode for that category |
| **Pin** (up to 3) | Compare strip appears. Pre-built quick pick: "Downtown vs. Oakland" |
| Map mode **Hot spots** | LISA classes: red = High–High, blue = Low–Low, light = outliers, grey = not significant |
| Year slider ▶ play | Animates the choropleth by year (precomputed per-year table, so it stays smooth) |
| Restaurants control (High violations / All / Off) | Default **High violations**: facilities with 5+ inspections at 1.5×+ their facility type's rate, sized by how far above. Hover: inspections, rate vs. its facility-type average, top 3 violation types. Click (or pick it in the **restaurant search**, or in the profile's "Highest-violation restaurants" list): facility card (inspection history stacked by severity with enforcement markers, violation types cited). Read from the fact tables, so no extra serving table |
| Layout | Answers first: each sub-question opens with a one-sentence answer and 2–3 key figures computed from the filters; the full statistical paragraph sits under a collapsed "How we know". Years stay visible, the other filters (and Neighborhoods/Areas) sit behind "Filters" with a summary line. One search box finds neighborhoods and restaurants. The map controls are one row; Plotly toolbars are hidden. Funnel and frequency scatter share one panel (tab); the full ranking and the violation-mix heatmap are collapsed `<details>` panels; the measure toggle sits with Q3b. No KPI strip: the profile shows the city rate once |
| Facility mix switch | Rates become indirectly standardized (expected = inspections × city rate of the facility type and year); map, funnel, table, compare and hot spots follow |
| Filters | Recompute from `serving.q3_hood_year_*` tables (small: 90 hoods × 12 years × filters). Cached with `flask-caching` |

Selection state lives in a `dcc.Store` so every component reacts to one source of truth.

### 4.7 Design notes

- Sequential single-hue palette for rates; diverging palette (blue ↔ red, centered at LQ = 1 / city mean) for over/under-representation; hatch or grey for insufficient data. Colorblind-safe, and works in light and dark.
- Every rate has its *n* nearby. Every comparison says "vs city average".
- The legend states the metric in plain words, e.g. "Violations per routine inspection, smoothed".
- A short "How to read this" expander explains smoothing, LQ and the funnel plot in two sentences each.

### 4.8 Q3 serving tables (precomputed, so the page never does heavy work)

| Table | Grain |
|---|---|
| `serving.q3_hood_year` | neighborhood × year × purpose_group × severity × category_group: inspections, violations, high-inspections, facilities |
| `serving.q3_hood_summary` | neighborhood (all years): raw/routine/smoothed rate, CI, rank, flags |
| `serving.q3_hood_category` | neighborhood × violation category: count, share, LQ, z |
| `serving.q3_spatial_stats` | violation category: Moran's I, p-value |
| `serving.q3_lisa` | neighborhood × metric/category: LISA class, p-value |
| `serving.q3_area_*` | the same at `area_group` level |

Smoothing for arbitrary filter combinations is done in the callback (cheap: 90 rows). The summary table holds the default view.

---

## 5. Build phases

| Phase | Deliverable | Owner (proposed) |
|---|---|---|
| **P0 Foundation** | `serving/00_dims_facts.sql`, `build_serving.py` skeleton, `dashboard/` shell (app, db.py read-only, theme, filter bar, KPI card), Overview page, simplified GeoJSON, README "run the dashboard" section, secret guard | Luke + Ryan (today) |
| P1 Q3 core | Q3 marts, map with hover/click/search, profile panel, ranked table | Luke + Ryan |
| P2 Q3 analysis | EB smoothing, funnel plot, LQ heatmap, Moran's I / LISA, compare mode, area level, year animation | Luke + Ryan |
| P1/P2 Q1, Q2 | Marts + pages on the shared shell | Q1 and Q2 owners |
| P3 Polish | Linked highlighting everywhere, "how to read" text, performance check, optional deploy (Render/Railway with env vars set in the host, never in the repo) | All |

Notebook vs. scripts: the serving build lives in `serving/` scripts (not the notebook) so the dashboard can be rebuilt without re-running ingestion, and so notebooks merge less.

---

## 6. Open questions for the team

1. **`rating = 'N'`**: what does it mean in the ACHD data? (Plan: exclude from violation counts until confirmed.)
2. **Nonprofit status**: resolved by matching the 2025-present file's `nonprofit` field (§3.1). It is a 2025
   snapshot, so it covers facilities still operating in 2025 and assumes status did not change.
3. **Read-only DB role**: who can create `dashboard_ro`, and then rotate the shared password?
4. **Category groups (Q2)** and **area groups (Q3)**: agree on both CSVs before building marts.
5. **Hosting**: local only for the demo, or a hosted URL? (Changes nothing in code; affects where env vars are set.)
6. Everyone's `.env` should use the `.env.example` host. The other endpoint is empty.
