"""Derive serving/facility_nonprofit.csv: nonprofit status for legacy facilities (Q1).

The 2014-2025 files have no nonprofit field. The WPRDC 2025-present inspections file does
(`nonprofit` = Yes / No / blank), but its IDs do not match the legacy facility IDs, so facilities are
matched on name, address and business start date instead. Run from the repo root, then commit the CSV:

    python serving/fetch_nonprofit.py

Matching, in order; each step only fills facilities still unmatched, and a key is used only when it
points to exactly one legacy facility (or exactly one that is still active, status 1):
  1. name + street number + zip + business start date
  2. name + street number + street + zip
  3. street number + street + zip + business start date
  4. name + zip + business start date
Names and streets are normalized (case, punctuation, spacing, common street-suffix abbreviations).
Facilities with a blank value, or with conflicting values across matches, are left out.

The flag is a 2025 snapshot, applied to each matched facility's whole 2014-2025 history. Reads
staging.facilities only; writes nothing to the database.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_serving import SERVING_DIR, connect  # noqa: E402

RESOURCE = "1c9cf8d8-f3db-4364-b925-d7078c2fb02f"   # WPRDC: food facility inspections, Aug 2025 to present
API = "https://data.wprdc.org/api/3/action/datastore_search_sql"
OUT = SERVING_DIR / "facility_nonprofit.csv"
SUFFIX = {"AVENUE": "AV", "AVE": "AV", "STREET": "ST", "ROAD": "RD", "DRIVE": "DR", "BOULEVARD": "BLVD",
          "LANE": "LN", "PLACE": "PL", "COURT": "CT", "HIGHWAY": "HWY", "PARKWAY": "PKWY", "SQUARE": "SQ",
          "TERRACE": "TER", "CIRCLE": "CIR", "PLAZA": "PLZ", "PIKE": "PI", "WEST": "W", "EAST": "E", "NORTH": "N",
          "SOUTH": "S", "MOUNT": "MT", "SAINT": "ST", "EXTENSION": "EXT", "CENTER": "CTR"}
KEYS = [("name+num+zip+start", ["k_name", "k_num", "k_zip", "k_start"]),
        ("name+num+street+zip", ["k_name", "k_num", "k_street", "k_zip"]),
        ("num+street+zip+start", ["k_num", "k_street", "k_zip", "k_start"]),
        ("name+zip+start", ["k_name", "k_zip", "k_start"])]


def _clean(s) -> str:
    if s is None or (isinstance(s, float) and s != s):
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", str(s).upper())).strip()


def _keys(df: pd.DataFrame, name, num, street, zip_, start) -> pd.DataFrame:
    return pd.DataFrame({
        "k_name": df[name].map(lambda s: _clean(s).replace(" ", "")),
        "k_num": df[num].map(lambda s: _clean(s).split(" ")[0] if _clean(s) else ""),
        "k_street": df[street].map(lambda s: " ".join(SUFFIX.get(w, w) for w in _clean(s).split())),
        "k_zip": df[zip_].fillna("").astype(str).str[:5],
        "k_start": df[start].fillna("").astype(str).str[:10],
    }, index=df.index)


def fetch_new() -> pd.DataFrame:
    sql = (f'SELECT DISTINCT facility_name, num, street, zip_code, bus_st_date, nonprofit FROM "{RESOURCE}"')
    with urllib.request.urlopen(f"{API}?{urllib.parse.urlencode({'sql': sql})}", timeout=120) as r:
        res = json.load(r)
    if not res.get("success"):
        sys.exit("WPRDC query failed")
    return pd.DataFrame(res["result"]["records"])


def main():
    new = fetch_new()
    new = new.join(_keys(new, "facility_name", "num", "street", "zip_code", "bus_st_date"))
    pg = connect()
    with pg, pg.cursor() as cur:
        cur.execute("""SELECT facility_id, facility_name, street_number, street, zip,
                              business_start_date::text, status_code FROM staging.facilities""")
        old = pd.DataFrame(cur.fetchall(), columns=["facility_id", "facility_name", "street_number", "street",
                                                    "zip", "start_date", "status_code"])
    pg.close()
    old = old.join(_keys(old, "facility_name", "street_number", "street", "zip", "start_date"))

    new["facility_id"], new["match_method"] = pd.NA, pd.NA
    for label, k in KEYS:
        cand = old[(old[k] != "").all(axis=1)]
        pick = {}
        for key, g in cand.groupby(k):
            active = g[g.status_code == 1]
            if len(g) == 1:
                pick[key] = g.facility_id.iloc[0]
            elif len(active) == 1:
                pick[key] = active.facility_id.iloc[0]
        todo = new.facility_id.isna() & (new[k] != "").all(axis=1)
        hit = new.loc[todo, k].apply(tuple, axis=1).map(pick).dropna()
        new.loc[hit.index, "facility_id"] = hit
        new.loc[hit.index, "match_method"] = label
        print(f"  {label:<22} {len(hit):>6} matched")

    m = new.dropna(subset=["facility_id", "nonprofit"])
    m = m[m.nonprofit.isin(["Yes", "No"])]
    per = m.groupby("facility_id").agg(values=("nonprofit", "nunique"), nonprofit=("nonprofit", "first"),
                                       match_method=("match_method", "first"))
    conflicts = int((per["values"] > 1).sum())
    per = per[per["values"] == 1]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["facility_id", "nonprofit", "match_method"])
        for fid, row in per.sort_index().iterrows():
            w.writerow([int(fid), "true" if row.nonprofit == "Yes" else "false", row.match_method])
    n_new = new[["k_name", "k_num", "k_street", "k_zip", "k_start"]].drop_duplicates().shape[0]
    print(f"  {n_new} facilities in the 2025 file; {new.facility_id.notna().sum()} rows matched; "
          f"{conflicts} dropped for conflicting values")
    print(f"  wrote {OUT.relative_to(SERVING_DIR.parent)}: {len(per)} facilities "
          f"({(per.nonprofit == 'Yes').sum()} nonprofit)")


if __name__ == "__main__":
    main()
