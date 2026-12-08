# pittsburgh-food-safety
95-815: Data Engineering Project, Group 7

**Which food safety violations keep recurring in Pittsburgh, and where do they concentrate?**

We built an end-to-end pipeline for Allegheny County restaurant inspection data, linked to City of Pittsburgh neighborhoods. Raw food safety violation counts are misleading because busier facilities get inspected more and cited more. This dashboard compares violations per routine inspection, accounts for how often each facility is inspected, and tests which differences are statistically significant.

**[Watch the dashboard walkthrough here](https://drive.google.com/file/d/14KHxyaRkhL-uNwCPeMDoTQEpcBTEi0rp/view?usp=sharing)**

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

## Setup (once per person)

```bash
git clone https://github.com/tanishakhabe/pittsburgh-food-safety.git
cd pittsburgh-food-safety
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then fill in the host, username and password
```

Open `food_safety_pipeline.ipynb` in VS Code or Jupyter, choose the `.venv` kernel, and **Run All**.

## Re-running

The notebook can be run any number of times:

- `raw` tables are dropped and reloaded from the files, so you never get duplicate rows.
- `staging` tables are dropped and rebuilt from `raw`, so cleaning is never applied twice.
- MongoDB documents are upserted by id.
- Only `meta.load_log` and `meta.dq_log` grow. Each run is tagged with a `run_id`.

Because each run rebuilds shared tables, **post in the group chat before running it**, so two people don't run it at the same time.


## Dashboard

Plan and design: [`docs/DASHBOARD_PLAN.md`](docs/DASHBOARD_PLAN.md).

```bash
pip install -r requirements.txt
python serving/fetch_nonprofit.py # optional: regenerates serving/facility_nonprofit.csv from WPRDC
python serving/build_serving.py   # rebuilds the serving schema + map files (tell the group first)
python -m dashboard.app           # http://127.0.0.1:8050   (DASH_DEBUG=1 for hot reload)
```

| Path | What |
|---|---|
| `serving/*.sql` | `staging` → `serving`: shared dims/facts (`00_`), then one mart file per research question |
| `serving/category_groups.csv`, `serving/area_groups.csv` | Reviewed mappings: facility categories → facility types (Q2), neighborhood → named area (Q3) |
| `serving/facility_nonprofit.csv` | Nonprofit flag per legacy facility (Q1), matched from the WPRDC 2025-present file by `serving/fetch_nonprofit.py` |
| `dashboard/db.py` | The only module that touches credentials; read-only sessions |
| `dashboard/data.py` | Cached loaders + shared stats (smoothed rates, location quotients) |
| `dashboard/pages/` | One file per page: `overview`, `q1_violations`, `q2_facility_types`, `q3_neighborhoods`, `methods` |

The dashboard reads only the `serving` schema and only sends aggregates to the browser.
