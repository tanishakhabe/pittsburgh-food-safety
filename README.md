# pittsburgh-food-safety
95-815: Data Engineering Project, Group 7

**Which food safety violations keep recurring in Pittsburgh, and where do they concentrate?**

We built an end-to-end pipeline for Allegheny County restaurant inspection data, linked to City of Pittsburgh neighborhoods. Raw food safety violation counts are misleading because busier facilities get inspected more and cited more. This dashboard compares violations per routine inspection, accounts for how often each facility is inspected, and tests which differences are statistically significant.

**[Watch the dashboard walkthrough here.](https://drive.google.com/file/d/14KHxyaRkhL-uNwCPeMDoTQEpcBTEi0rp/view?usp=sharing)**

## Research Questions
1. Which violations are cited most often, and which keep coming back at the same facility?
2. How do the type and severity of violations differ across facility types (restaurants, bars, etc.)?
3. How do violation rates and violation types differ across Pittsburgh neighborhoods?


## Findings
1. Cleaning and temperature control are the violations that matter the most and keep coming back.
2. Full-service restaurants (with a liquor license) are cited far more often than any other kind of facility.
3. Neighborhood violations-per-routine-inspection rates really differ, but high-violation areas don't cluster together. The type of violation does.

**The whole ingestion and staging pipeline is in one notebook:
[`food_safety_pipeline.ipynb`](food_safety_pipeline.ipynb).**

## Data sources

| Dataset | Provider | Format | Rows | Stored in |
|---|---|---|---|---|
| [Food facility inspections 2014–2025](https://data.wprdc.org/dataset/allegheny-county-restaurant-food-facility-inspection-violations/resource/4ea730d8-2bf9-4783-b0a5-b41ed687097e) | Allegheny County Health Dept (WPRDC) | CSV | 124,674 | Postgres `raw.inspections_2014_2025` |
| [Inspection violations 2014–2025](https://data.wprdc.org/dataset/allegheny-county-restaurant-food-facility-inspection-violations/resource/1a1329e2-418c-4bd3-af2c-cc334e7559af) | Allegheny County Health Dept (WPRDC) | CSV | 405,474 | Postgres `raw.violations_2014_2025` |
| [Geocoded food facilities](https://data.wprdc.org/dataset/allegheny-county-restaurant-food-facility-inspection-violations/resource/112a3821-334d-4f3f-ab40-4de1220b1a0a) | Allegheny County Health Dept (WPRDC) | CSV | 32,245 | Postgres `raw.geocoded_facilities` |
| [Neighborhood boundaries](https://data.wprdc.org/dataset/neighborhoods2/resource/4af8e160-57e9-4ebf-a501-76ca1b42fc99) | City of Pittsburgh (WPRDC) | GeoJSON | 90 features | MongoDB `group7.neighborhoods_geojson` |

How they join:

- `inspections.encounter = violations.encounter`: one inspection, many violations
- `inspections.id = violations.id = geocoded_facilities.id`: the facility
- facility `x`/`y` point inside a neighborhood polygon (PostGIS `ST_Contains`): the neighborhood

## Where things live

| What | Where |
|---|---|
| Pipeline code | `food_safety_pipeline.ipynb` in this repo |
| Tabular data | AWS RDS PostgreSQL, a single instance with these schemas: `raw` → `staging` → `serving`, plus `meta` |
| GeoJSON | MongoDB Atlas, database `group7` |
| Credentials | `.env` on your own machine (git-ignored) |
| Downloaded files | `data/` on your own machine (git-ignored; the violations CSV is too big for GitHub) |

Postgres schemas:

- `raw`: source files exactly as downloaded. All columns are `TEXT` with no constraints. **Never edit by hand.**
- `staging`: typed, cleaned, de-duplicated tables with primary keys, foreign keys and checks.
- `serving`: analysis-ready tables (Milestone 3).
- `meta`: `load_log` (every raw load), `dq_log` (every data-quality check and the action taken), and safe-cast helper functions.

## Run the dashboard locally

You'll need Python 3 and a `.env` file with the team's database login. Ask a teammate for the values; don't commit the file.

```bash
git clone https://github.com/tanishakhabe/pittsburgh-food-safety.git
cd pittsburgh-food-safety
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then fill in the values from your team
python -m dashboard.app            # open http://127.0.0.1:8050
```

| Path | What it does |
|---|---|
| `serving/00_dims_facts.sql` | Builds the shared `serving` tables: facility and neighborhood dimensions, inspection and violation facts |
| `serving/10_q1_violations.sql`, `20_q2_facility_types.sql`, `30_q3_neighborhoods.sql` | One mart file per research question |
| `serving/build_serving.py` | Runs the SQL files in order and rebuilds the `serving` schema |
| `serving/category_groups.csv` | Reviewed mapping from raw facility categories to facility types (Q2) |
| `serving/area_groups.csv` | Reviewed mapping from neighborhoods to named areas, such as Downtown and Oakland (Q3) |
| `serving/facility_nonprofit.csv` | Nonprofit flag for each facility, matched by `serving/fetch_nonprofit.py` from the WPRDC 2025-present file (Q1) |
| `dashboard/db.py` | The only module that reads credentials; opens read-only sessions |
| `dashboard/data.py` | Cached data loaders and the statistics shared across pages (smoothed rates, Moran's I, multiple-testing correction) |
| `dashboard/components.py`, `dashboard/theme.py` | Shared layout components and the chart theme, including dark mode |
| `dashboard/pages/` | One file per page: `overview`, `q1_violations`, `q2_facility_types`, `q3_neighborhoods`, `methods` |
| `dashboard/assets/` | Stylesheet and neighborhood boundary files used by the map |

The dashboard reads only the `serving` schema and sends only aggregated results to the browser.
