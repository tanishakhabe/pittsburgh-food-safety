"""Build the `serving` schema from `staging` and export map geometry for the dashboard.

Run after the pipeline notebook (from the repo root):

    python serving/build_serving.py

Steps
  1. Load the reviewed reference CSVs into serving.ref_* tables.
  2. Run serving/*.sql in name order (00 shared dims/facts, then 10/20/30 marts).
  3. Export simplified neighborhood and area polygons to dashboard/assets/.

Every table is dropped and rebuilt, so it is safe to re-run. It rebuilds shared
tables, so tell the group before running it (same rule as the notebook).
Credentials come from the git-ignored .env (PG* variables); nothing is printed.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import execute_values

ROOT = Path(__file__).resolve().parents[1]
SERVING_DIR = ROOT / "serving"
ASSETS_DIR = ROOT / "dashboard" / "assets"
SIMPLIFY_TOLERANCE = 0.0001  # degrees (~10 m): keeps shapes crisp, cuts vertices a lot

load_dotenv(ROOT / ".env")


def connect():
    missing = [k for k in ("PGHOST", "PGUSER", "PGPASSWORD") if not os.getenv(k)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)} in .env (copy .env.example and fill it in).")
    return psycopg2.connect(
        host=os.environ["PGHOST"], port=os.getenv("PGPORT", "5432"),
        dbname=os.getenv("PGDATABASE", "postgres"),
        user=os.environ["PGUSER"], password=os.environ["PGPASSWORD"],
        sslmode=os.getenv("PGSSLMODE", "require"), connect_timeout=15,
        application_name="pgh-food-safety-serving-build",
    )


def load_ref(cur, table: str, csv_name: str, ddl: str):
    with open(SERVING_DIR / csv_name, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header, data = rows[0], rows[1:]
    cur.execute(f"DROP TABLE IF EXISTS serving.{table} CASCADE; CREATE TABLE serving.{table} ({ddl})")
    execute_values(cur, f"INSERT INTO serving.{table} ({', '.join(header)}) VALUES %s", data)
    print(f"  serving.{table:<24} {len(data):>6} rows  (from {csv_name})")


def export_geojson(cur, query: str, out: Path):
    cur.execute(query)
    features = [
        {"type": "Feature", "id": fid, "properties": props, "geometry": json.loads(geom)}
        for fid, props, geom in cur.fetchall()
    ]
    out.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")),
                   encoding="utf-8")
    print(f"  {out.relative_to(ROOT)}  {len(features)} features, {out.stat().st_size / 1024:.0f} KB")


def main():
    t0 = time.time()
    pg = connect()
    with pg, pg.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS serving")

        print("1. Reference tables")
        load_ref(cur, "ref_category_group", "category_groups.csv",
                 "category_code INT PRIMARY KEY, category_label TEXT NOT NULL, category_group TEXT NOT NULL")
        load_ref(cur, "ref_area_group", "area_groups.csv",
                 "neighborhood TEXT PRIMARY KEY, area_group TEXT NOT NULL")
        cur.execute("""SELECT count(*) FROM staging.neighborhoods n
                       WHERE NOT EXISTS (SELECT 1 FROM serving.ref_area_group a WHERE a.neighborhood = n.neighborhood)""")
        if (unmapped := cur.fetchone()[0]):
            raise RuntimeError(f"{unmapped} neighborhoods missing from area_groups.csv")
        # Derived by serving/fetch_nonprofit.py from the WPRDC 2025-present file (Q1 nonprofit status)
        load_ref(cur, "ref_facility_nonprofit", "facility_nonprofit.csv",
                 "facility_id BIGINT PRIMARY KEY, nonprofit BOOLEAN NOT NULL, match_method TEXT NOT NULL")

        print("2. Serving SQL")
        for sql_file in sorted(SERVING_DIR.glob("*.sql")):
            t = time.time()
            cur.execute(sql_file.read_text(encoding="utf-8"))
            print(f"  {sql_file.name:<28} {time.time() - t:5.1f}s")

        cur.execute("""
            SELECT table_name,
                   (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM serving.%I', table_name),
                                                        false, true, '')))[1]::text::bigint
            FROM information_schema.tables WHERE table_schema = 'serving' ORDER BY 1""")
        for name, n in cur.fetchall():
            print(f"    serving.{name:<26} {n:>9,}")

        print("3. Map geometry")
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        export_geojson(cur, f"""
            SELECT n.neighborhood_id,
                   json_build_object('name', n.neighborhood, 'area', d.area_group),
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(n.geom, {SIMPLIFY_TOLERANCE}), 5)
            FROM staging.neighborhoods n JOIN serving.dim_neighborhood d USING (neighborhood_id)
            ORDER BY 1""", ASSETS_DIR / "neighborhoods.geojson")
        export_geojson(cur, f"""
            SELECT d.area_group,
                   json_build_object('name', d.area_group, 'area', d.area_group),
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_Union(ST_Buffer(n.geom, 0.00002)), {SIMPLIFY_TOLERANCE}), 5)
            FROM staging.neighborhoods n JOIN serving.dim_neighborhood d USING (neighborhood_id)
            GROUP BY d.area_group ORDER BY 1""", ASSETS_DIR / "areas.geojson")
        # Contiguity (queen-style, ~20 m tolerance for digitizing gaps) for Moran's I / LISA
        cur.execute("""
            SELECT a.neighborhood_id, array_agg(b.neighborhood_id ORDER BY b.neighborhood_id)
            FROM staging.neighborhoods a
            JOIN staging.neighborhoods b
              ON a.neighborhood_id <> b.neighborhood_id AND ST_DWithin(a.geom, b.geom, 0.0002)
            GROUP BY 1""")
        hood_adj = {str(k): v for k, v in cur.fetchall()}
        cur.execute("""
            WITH areas AS (
                SELECT d.area_group, ST_Union(n.geom) AS geom
                FROM staging.neighborhoods n JOIN serving.dim_neighborhood d USING (neighborhood_id)
                GROUP BY 1)
            SELECT a.area_group, array_agg(b.area_group ORDER BY b.area_group)
            FROM areas a JOIN areas b ON a.area_group <> b.area_group AND ST_DWithin(a.geom, b.geom, 0.0002)
            GROUP BY 1""")
        area_adj = dict(cur.fetchall())
        out = ASSETS_DIR / "adjacency.json"
        out.write_text(json.dumps({"neighborhood": hood_adj, "area": area_adj}), encoding="utf-8")
        print(f"  {out.relative_to(ROOT)}  {len(hood_adj)} neighborhoods, {len(area_adj)} areas with neighbors")
    pg.close()
    print(f"Done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
