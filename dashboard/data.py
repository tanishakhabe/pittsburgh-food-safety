"""Cached data access + statistics shared by the pages.

Serving tables are small aggregates, so each one is loaded once per process and
filtered in memory. Restart the app (or call `refresh()`) after rebuilding serving.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.stats import norm, spearmanr

from dashboard.db import query

ASSETS = Path(__file__).resolve().parent / "assets"
MIN_INSPECTIONS = 30          # below this a unit is shown as "insufficient data"
Z95, Z998 = 1.96, 3.09        # funnel-plot control limits
FDR_ALPHA = 0.05              # Benjamini-Hochberg false discovery rate for every family of tests
Q2_MIN_ROUTINE_INSPECTIONS = 200
SEV_COLS = {"high": "v_high", "medium": "v_medium", "low": "v_low", "unknown": "v_unknown"}
# How a violation type is measured in a unit. "share": its share of the unit's violations (the mix, which
# does not depend on how often the unit is inspected). "rate": its citations per inspection.
TYPE_MEASURES = ("share", "rate")


# ---------------------------------------------------------------------------
# Raw loaders (cached)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def neighborhoods() -> pd.DataFrame:
    return query("""SELECT neighborhood_id, neighborhood, area_group, sector, sq_miles, label_lon, label_lat
                    FROM serving.dim_neighborhood ORDER BY neighborhood""")


@lru_cache(maxsize=2)
def geojson(level: str) -> dict:
    name = "areas.geojson" if level == "area" else "neighborhoods.geojson"
    return json.loads((ASSETS / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def hood_year() -> pd.DataFrame:
    return query("SELECT * FROM serving.q3_hood_year")


@lru_cache(maxsize=1)
def hood_category_year() -> pd.DataFrame:
    return query("SELECT * FROM serving.q3_hood_category_year")


@lru_cache(maxsize=1)
def hood_facility_year() -> pd.DataFrame:
    """Active facilities per neighborhood x year x facility group: facilities with at least one inspection
    of any purpose that year. Summed over years this is facility-years, the denominator of inspection
    frequency. A facility has one neighborhood and one group, so sums across rows never double count."""
    return query("""SELECT f.neighborhood_id, i.year, f.category_group,
                           count(DISTINCT i.facility_id) AS active_facilities
                    FROM serving.fact_inspection i
                    JOIN serving.dim_facility f ON f.facility_id = i.facility_id
                    WHERE f.in_city
                    GROUP BY 1, 2, 3""")


@lru_cache(maxsize=1)
def facilities() -> pd.DataFrame:
    return query("SELECT * FROM serving.q3_facility WHERE lon IS NOT NULL")


@lru_cache(maxsize=1)
def q1_category_summary() -> pd.DataFrame:
    return query("SELECT * FROM serving.q1_category_summary ORDER BY violations DESC")


@lru_cache(maxsize=1)
def q1_recurrence() -> pd.DataFrame:
    d = query("SELECT * FROM serving.q1_recurrence")
    return d.assign(recur=d.cited_again_next / d.cited_with_next, base=d.cited_with_prev / d.routine_with_prev,
                    lift=lambda x: x.recur / x.base)


@lru_cache(maxsize=1)
def q1_placard() -> pd.DataFrame:
    return query("SELECT * FROM serving.q1_placard")


@lru_cache(maxsize=1)
def q1_facility_year() -> pd.DataFrame:
    return query("SELECT * FROM serving.q1_facility_year")


@lru_cache(maxsize=1)
def q2_group_summary() -> pd.DataFrame:
    return query("SELECT * FROM serving.q2_group_summary")


@lru_cache(maxsize=1)
def q2_group_category() -> pd.DataFrame:
    return query("SELECT * FROM serving.q2_group_category")


@lru_cache(maxsize=1)
def q2_group_severity() -> pd.DataFrame:
    return query("SELECT * FROM serving.q2_group_severity")


def q2_group_rates() -> pd.DataFrame:
    d = q2_group_summary().copy()
    d["rate"] = np.nan
    has_inspections = d.routine_inspections > 0
    d.loc[has_inspections, "rate"] = (
        d.loc[has_inspections, "routine_violations"] / d.loc[has_inspections, "routine_inspections"]
    )
    d["rank_eligible"] = d.routine_inspections >= Q2_MIN_ROUTINE_INSPECTIONS
    return d


def q2_ranked_group_rates() -> pd.DataFrame:
    d = q2_group_rates()
    return d.loc[d.rank_eligible & d.rate.notna()].sort_values("rate").reset_index(drop=True)


@lru_cache(maxsize=1)
def overview_kpis() -> dict:
    row = query("""
        SELECT (SELECT count(*) FROM serving.fact_inspection)                    AS inspections,
               (SELECT count(*) FROM serving.fact_violation)                     AS violations,
               (SELECT count(*) FROM serving.dim_facility)                       AS facilities,
               (SELECT count(*)
                FROM serving.fact_inspection i
                JOIN serving.dim_facility f USING (facility_id)
                WHERE f.in_city)                                                 AS city_inspections,
               (SELECT coalesce(sum(i.n_violations), 0)
                FROM serving.fact_inspection i
                JOIN serving.dim_facility f USING (facility_id)
                WHERE f.in_city)                                                 AS city_violations,
               (SELECT count(*) FROM serving.dim_facility WHERE in_city)         AS city_facilities,
               (SELECT coalesce(sum(n_violations)::float / nullif(count(*), 0), 0)
                FROM serving.fact_inspection
                WHERE purpose_group = 'Routine')                                 AS routine_rate,
               (SELECT count(*) FROM serving.dim_neighborhood)                   AS neighborhoods,
               (SELECT min(inspection_date) FROM serving.fact_inspection)        AS first_date,
               (SELECT max(inspection_date) FROM serving.fact_inspection)        AS last_date
    """).iloc[0]
    return row.to_dict()


def year_bounds() -> tuple[int, int]:
    hy = hood_year()
    return int(hy.year.min()), int(hy.year.max())


def violation_categories() -> list[str]:
    return (hood_category_year().groupby("violation_category").violations.sum()
            .sort_values(ascending=False).index.tolist())


def category_groups() -> list[str]:
    return sorted(hood_year().category_group.unique().tolist())


def refresh():
    for fn in (neighborhoods, geojson, hood_year, hood_category_year, hood_facility_year, facilities,
               facility_year, facility_category_year, facility_points,
               q1_category_summary, q1_recurrence, q1_placard, q1_facility_year, q1_status, q1_nonprofit,
               q1_enforcement, q1_placard_rates, q2_group_summary, q2_group_category, q2_group_severity,
               overview_kpis, lisa_rates, lisa_category, category_moran):
        fn.cache_clear()


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Filters:
    years: tuple[int, int]
    routine_only: bool = True
    severities: tuple[str, ...] = ("high", "medium", "low", "unknown")
    groups: tuple[str, ...] = ()          # empty = all facility groups
    adjust_mix: bool = False              # Q3: compare each unit with what its facility mix predicts

    @classmethod
    def from_inputs(cls, years, routine, severities, groups, mix=None) -> "Filters":
        lo, hi = year_bounds()
        years = tuple(years) if years else (lo, hi)
        sev = tuple(severities) if severities else tuple(SEV_COLS)
        return cls(years=(int(years[0]), int(years[1])), routine_only=bool(routine),
                   severities=sev, groups=tuple(groups or ()), adjust_mix=bool(mix))


def _apply(df: pd.DataFrame, f: Filters, purpose: bool = True) -> pd.DataFrame:
    """Year range, facility groups and (if `purpose`) the routine-only filter."""
    m = df.year.between(*f.years)
    if purpose and f.routine_only:
        m &= df.purpose_group.eq("Routine")
    if f.groups:
        m &= df.category_group.isin(f.groups)
    return df[m]


def _with_unit(df: pd.DataFrame, level: str) -> pd.DataFrame:
    """Attach the map unit key: neighborhood_id, or area_group name."""
    if level == "area":
        hoods = neighborhoods()[["neighborhood_id", "area_group"]]
        return df.merge(hoods, on="neighborhood_id").rename(columns={"area_group": "unit"})
    return df.assign(unit=df.neighborhood_id)


def units(level: str) -> pd.DataFrame:
    """All map units with display name and area, whether or not they have data."""
    h = neighborhoods()
    if level == "area":
        u = h.groupby("area_group", as_index=False).agg(n_hoods=("neighborhood", "count"))
        return u.assign(unit=u.area_group, name=u.area_group, area=u.area_group)[["unit", "name", "area"]]
    return h.assign(unit=h.neighborhood_id, name=h.neighborhood, area=h.area_group)[["unit", "name", "area"]]


# ---------------------------------------------------------------------------
# Q3 statistics
# ---------------------------------------------------------------------------
def _eb_prior(v: np.ndarray, n: np.ndarray) -> tuple[float, float, float]:
    """Gamma-Poisson empirical-Bayes prior (method of moments). Returns (mean, alpha, beta)."""
    keep = n > 0
    v, n = v[keep], n[keep]
    m = v.sum() / n.sum() if n.sum() else 0.0
    if len(n) < 3 or m == 0:
        return m, 0.0, 0.0
    r = v / n
    s2 = (n * (r - m) ** 2).sum() / n.sum() - m / n.mean()   # between-unit variance
    s2 = max(s2, 1e-6)
    return m, m * m / s2, m / s2


def unit_rates(level: str, f: Filters) -> tuple[pd.DataFrame, float]:
    """One row per map unit: rates, smoothed rate, CI, funnel flag and rank. Returns (frame, city_rate).

    `expected` is the violations the unit would have at the city rate of each facility group in each year
    (indirect standardization), and `mix_ratio` = violations / expected. With f.adjust_mix the rate, smoothing,
    interval and flag are computed on `exposure` = expected / city rate ("mix-weighted inspections") instead
    of inspections, so `rate` becomes the indirectly standardized rate: city rate x mix_ratio.
    """
    d = _with_unit(_apply(hood_year(), f), level)
    d = d.assign(v=d[[SEV_COLS[s] for s in f.severities]].sum(axis=1))
    strata = d.groupby(["category_group", "year"])[["inspections", "v"]].transform("sum")
    d["expected"] = d.inspections * (strata.v / strata.inspections.where(strata.inspections > 0)).fillna(0)
    agg = d.groupby("unit").agg(inspections=("inspections", "sum"), violations=("v", "sum"),
                                insp_with_high=("insp_with_high", "sum"), v_repeat=("v_repeat", "sum"),
                                v_total=("violations", "sum"), expected=("expected", "sum"))
    out = units(level).merge(agg, left_on="unit", right_index=True, how="left").fillna(
        {"inspections": 0, "violations": 0, "insp_with_high": 0, "v_repeat": 0, "v_total": 0, "expected": 0})

    city = out.violations.sum() / out.inspections.sum() if out.inspections.sum() else 0.0
    with np.errstate(divide="ignore", invalid="ignore"):
        out["mix_ratio"] = np.where(out.expected > 0, out.violations / out.expected, np.nan)
    out["exposure"] = out.expected / city if (f.adjust_mix and city) else out.inspections
    n, v = out.exposure.to_numpy(float), out.violations.to_numpy(float)
    m, a, b = _eb_prior(v, n)
    # Dispersion index of violations per inspection (variance / mean, city-wide under these filters).
    # Violations arrive in bunches, so plain Poisson intervals would be far too narrow. Computed on all
    # severities and applied to any severity subset (approximation).
    ti, tv, tsq = d.inspections.sum(), d.violations.sum(), d.v_sq.sum()
    mean_all = tv / ti if ti else 0.0
    phi = max(1.0, (tsq / ti - mean_all ** 2) / mean_all) if mean_all else 1.0
    with np.errstate(divide="ignore", invalid="ignore"):
        out["rate"] = np.where(n > 0, v / n, np.nan)
        out["smoothed"] = np.where(n > 0, (v + a) / (n + b), np.nan)
        half = Z95 * np.sqrt(phi * np.maximum(out.rate, 0) / n)
        out["ci_lo"] = np.where(n > 0, np.maximum(out.rate - half, 0), np.nan)
        out["ci_hi"] = np.where(n > 0, np.where(v > 0, out.rate + half, 3 * phi / n), np.nan)
        out["high_pct"] = np.where(out.inspections > 0, 100 * out.insp_with_high / out.inspections, np.nan)
        out["repeat_pct"] = np.where(out.v_total > 0, 100 * out.v_repeat / out.v_total, np.nan)
        se = np.sqrt(phi * m / n)
    out["sufficient"] = out.inspections >= MIN_INSPECTIONS
    out["phi"] = phi
    out["flag"] = np.select(
        [~out.sufficient, out.rate > m + Z95 * se, out.rate < m - Z95 * se],
        ["Insufficient data", "Above city", "Below city"], "Within range")
    out["rank"] = out.smoothed.where(out.sufficient).rank(ascending=False, method="min")

    # Inspection frequency: inspections (same purpose filter as the rate) per active facility-year.
    fy = _with_unit(_apply(hood_facility_year(), f, purpose=False), level)
    out["facility_years"] = out.unit.map(fy.groupby("unit").active_facilities.sum()).fillna(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        out["intensity"] = np.where(out.facility_years > 0, out.inspections / out.facility_years, np.nan)
    total_fy = out.facility_years.sum()
    out["city_intensity"] = out.inspections.sum() / total_fy if total_fy else np.nan
    return out, m


def bh_fdr(p) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values (q-values). NaNs are ignored and stay NaN."""
    p = np.asarray(p, dtype=float)
    q = np.full(p.shape, np.nan)
    ok = ~np.isnan(p)
    m = int(ok.sum())
    if m == 0:
        return q
    pv = p[ok]
    order = np.argsort(pv)
    adj = pv[order] * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(adj[::-1])[::-1]          # enforce monotonicity from the largest p down
    out = np.empty(m)
    out[order] = np.minimum(adj, 1.0)
    q[ok] = out
    return q


def unit_categories(level: str, f: Filters, measure: str = "share") -> pd.DataFrame:
    """Long frame unit x violation type, with both measures and the selected one's test.

    Always present
      c, unit_total, inspections, sufficient
      share, city_share, lq                   mix: share of the unit's violations vs city-wide share
      rate, smoothed_rate, city_rate          citations of this type per inspection (EB-smoothed per type)
    Selected `measure` ("share" or "rate")
      value, city_value, ratio                what the views plot; ratio is LQ or smoothed rate / city rate
      z, p, q, sig                            two-sided test against the city; q is the Benjamini-Hochberg
                                              q-value over all cells of units with enough inspections
    """
    if measure not in TYPE_MEASURES:
        raise ValueError(f"unknown violation-type measure: {measure}")
    r, _ = unit_rates(level, f)
    d = _with_unit(_apply(hood_category_year(), f), level)
    d = d.assign(c=d[[SEV_COLS[s] for s in f.severities]].sum(axis=1))
    t = d.groupby(["unit", "violation_category"], as_index=False).c.sum()
    cols = ["unit", "violation_category", "c", "unit_total", "inspections", "sufficient", "share", "city_share",
            "lq", "rate", "smoothed_rate", "city_rate", "value", "city_value", "ratio", "z", "p", "q", "sig"]
    inspected = r[r.inspections > 0]
    if t.empty or inspected.empty:
        return pd.DataFrame(columns=cols)
    # Complete the grid over every inspected unit so absent types count as 0 (matters for "under").
    grid = pd.MultiIndex.from_product([inspected.unit.tolist(), sorted(t.violation_category.unique())],
                                      names=["unit", "violation_category"])
    t = t.set_index(["unit", "violation_category"]).reindex(grid, fill_value=0).reset_index()
    by_unit = inspected.set_index("unit")
    t["inspections"] = t.unit.map(by_unit.inspections).astype(float)
    t["sufficient"] = t.unit.map(by_unit.sufficient).astype(bool)

    # Mix: share and location quotient, tested with the adjusted standardized residual of the
    # unit x type contingency table.
    total = t.c.sum()
    row = t.groupby("unit").c.transform("sum")
    col = t.groupby("violation_category").c.transform("sum")
    t["unit_total"] = row
    with np.errstate(divide="ignore", invalid="ignore"):
        t["share"] = t.c / row.replace(0, np.nan)
        t["city_share"] = col / total
        t["lq"] = t.share / t.city_share
        expected = row * col / total
        denom = np.sqrt(expected * (1 - row / total) * (1 - col / total))
        z_share = (t.c - expected) / denom.replace(0, np.nan)

    # Per inspection: raw and empirical-Bayes smoothed rate of each type (one prior per type), tested
    # against the city rate of that type with the same dispersion index as the overall rate. Citations
    # of a single type are less bunched than all violations together, so this is conservative.
    n_total = inspected.inspections.sum()
    t["rate"] = t.c / t.inspections
    t["city_rate"] = col / n_total
    t["smoothed_rate"] = t.rate
    for _cat, idx in t.groupby("violation_category").groups.items():
        g = t.loc[idx]
        _, a, b = _eb_prior(g.c.to_numpy(float), g.inspections.to_numpy(float))
        if a > 0 and b > 0:
            t.loc[idx, "smoothed_rate"] = (g.c + a) / (g.inspections + b)
    phi = float(r.phi.iloc[0])
    with np.errstate(divide="ignore", invalid="ignore"):
        exp_rate = t.inspections * t.city_rate
        z_rate = (t.c - exp_rate) / np.sqrt(phi * exp_rate).replace(0, np.nan)

    if measure == "share":
        t["value"], t["city_value"], t["ratio"], t["z"] = t.share, t.city_share, t.lq, z_share
    else:
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = t.smoothed_rate / t.city_rate.replace(0, np.nan)
        t["value"], t["city_value"], t["ratio"], t["z"] = t.smoothed_rate, t.city_rate, ratio, z_rate
    t["p"] = 2 * norm.sf(t.z.abs())
    t["q"] = bh_fdr(t.p.where(t.sufficient))
    t["sig"] = t.q.lt(FDR_ALPHA)              # NaN q (thin unit or untestable cell) is never significant
    return t[cols]


def intensity_vs_rate(level: str, f: Filters) -> tuple[float, float, int]:
    """Spearman correlation between inspection frequency and smoothed rate across units with enough
    inspections. Returns (rho, p, n)."""
    r, _ = unit_rates(level, f)
    ok = r[r.sufficient & r.intensity.notna() & r.smoothed.notna()]
    if len(ok) < 8:
        return np.nan, np.nan, len(ok)
    rho, p = spearmanr(ok.intensity, ok.smoothed)
    return float(rho), float(p), len(ok)


def unit_trend(level: str, f: Filters, unit) -> pd.DataFrame:
    """Violations per inspection by year for one unit and the city (year filter ignored for context)."""
    f_all = Filters(years=year_bounds(), routine_only=f.routine_only, severities=f.severities, groups=f.groups)
    d = _with_unit(_apply(hood_year(), f_all), level)
    d = d.assign(v=d[[SEV_COLS[s] for s in f.severities]].sum(axis=1))
    city = d.groupby("year").agg(inspections=("inspections", "sum"), v=("v", "sum"))
    one = d[d.unit == unit].groupby("year").agg(inspections=("inspections", "sum"), v=("v", "sum"))
    out = pd.DataFrame({"city": city.v / city.inspections})
    out["unit"] = one.v / one.inspections
    out["unit_n"] = one.inspections
    return out.reset_index()


def unit_severity(level: str, f: Filters, unit=None) -> pd.Series:
    d = _with_unit(_apply(hood_year(), f), level)
    if unit is not None:
        d = d[d.unit == unit]
    return d[[SEV_COLS[s] for s in SEV_COLS]].sum().rename(index={v: k for k, v in SEV_COLS.items()})


def unit_groups(level: str, f: Filters, unit) -> pd.DataFrame:
    d = _with_unit(_apply(hood_year(), f), level)
    d = d[d.unit == unit]
    return (d.groupby("category_group").agg(inspections=("inspections", "sum"), violations=("violations", "sum"))
            .assign(rate=lambda x: x.violations / x.inspections).sort_values("inspections", ascending=False))


def unit_facilities(level: str, unit) -> pd.DataFrame:
    fac = facilities()
    if level == "area":
        ids = neighborhoods().loc[lambda h: h.area_group == unit, "neighborhood_id"]
        return fac[fac.neighborhood_id.isin(ids)]
    return fac[fac.neighborhood_id == unit]


# ---------------------------------------------------------------------------
# Facility drill-down (map points and the facility card)
# ---------------------------------------------------------------------------
# Read straight from the fact tables, so the Q3 points need no extra serving table. Loaded on first use.
@lru_cache(maxsize=1)
def facility_year() -> pd.DataFrame:
    """City facilities x year x purpose group: inspections and violations by severity."""
    return query("""SELECT i.facility_id, i.year, i.purpose_group, count(*) AS inspections,
                           sum(i.n_violations) AS violations, sum(i.n_high) AS v_high, sum(i.n_medium) AS v_medium,
                           sum(i.n_low) AS v_low, sum(i.n_unknown) AS v_unknown, sum(i.n_repeat) AS v_repeat,
                           max(i.inspection_date) AS last_inspection
                    FROM serving.fact_inspection i
                    JOIN serving.dim_facility f ON f.facility_id = i.facility_id
                    WHERE f.in_city
                    GROUP BY 1, 2, 3""")


@lru_cache(maxsize=1)
def facility_category_year() -> pd.DataFrame:
    """City facilities x year x purpose group x violation type: citations by severity."""
    return query("""SELECT v.facility_id, v.year, i.purpose_group, v.violation_category,
                           count(*) FILTER (WHERE v.severity = 'high')    AS v_high,
                           count(*) FILTER (WHERE v.severity = 'medium')  AS v_medium,
                           count(*) FILTER (WHERE v.severity = 'low')     AS v_low,
                           count(*) FILTER (WHERE v.severity = 'unknown') AS v_unknown
                    FROM serving.fact_violation v
                    JOIN serving.fact_inspection i ON i.inspection_id = v.inspection_id
                    JOIN serving.dim_facility f    ON f.facility_id = v.facility_id
                    WHERE f.in_city
                    GROUP BY 1, 2, 3, 4""")


def _facility_filter(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    m = df.year.between(*f.years)
    if f.routine_only:
        m &= df.purpose_group.eq("Routine")
    return df[m]


@lru_cache(maxsize=16)
def facility_points(f: Filters) -> pd.DataFrame:
    """One row per city facility inspected under the filters (years, routine, severity, facility group):
    location, inspections, violations, rate, the city rate for its facility group, and its most cited types
    (`top_types`, HTML lines for the map tooltip)."""
    fac = facilities()
    if f.groups:
        fac = fac[fac.category_group.isin(f.groups)]
    sev = [SEV_COLS[x] for x in f.severities]
    fy = _facility_filter(facility_year(), f)
    fy = fy[fy.facility_id.isin(fac.facility_id)].assign(v=lambda x: x[sev].sum(axis=1))
    agg = fy.groupby("facility_id").agg(inspections=("inspections", "sum"), violations=("v", "sum"),
                                        v_high=("v_high", "sum"), last_inspection=("last_inspection", "max"))
    out = fac.drop(columns=["inspections", "violations", "v_high", "last_inspection"]).merge(
        agg, left_on="facility_id", right_index=True)
    out = out[out.inspections > 0]
    out["rate"] = out.violations / out.inspections
    grp = out.groupby("category_group")[["violations", "inspections"]].sum()
    out["group_rate"] = out.category_group.map(grp.violations / grp.inspections)

    c = _facility_filter(facility_category_year(), f)
    c = c[c.facility_id.isin(out.facility_id)].assign(v=lambda x: x[sev].sum(axis=1))
    t = c.groupby(["facility_id", "violation_category"], as_index=False).v.sum()
    t = t[t.v > 0].sort_values(["facility_id", "v", "violation_category"], ascending=[True, False, True])
    t["line"] = t.violation_category + " \u00d7" + t.v.astype(str)
    top = t.groupby("facility_id").head(3).groupby("facility_id").line.agg("<br>".join)
    out["top_types"] = out.facility_id.map(top).fillna("No violations cited")
    hoods = neighborhoods().set_index("neighborhood_id").neighborhood
    out["neighborhood"] = out.neighborhood_id.map(hoods).fillna("")
    return out.reset_index(drop=True)


def facility_detail(facility_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Every inspection and every violation of one facility (all years and purposes; the page filters)."""
    insp = query("""SELECT inspection_id, inspection_date, year, purpose, purpose_group, placard, n_violations,
                           n_high, n_medium, n_low, n_unknown, n_repeat
                    FROM serving.fact_inspection WHERE facility_id = :fid ORDER BY inspection_date""",
                 {"fid": int(facility_id)})
    viol = query("""SELECT inspection_id, violation_category, severity, is_repeat
                    FROM serving.fact_violation WHERE facility_id = :fid""", {"fid": int(facility_id)})
    return insp, viol


# ---------------------------------------------------------------------------
# Spatial statistics: Moran's I and LISA (local Moran), permutation inference
# ---------------------------------------------------------------------------
# 9,999 permutations give a smallest attainable p of 0.0001, fine enough for the Benjamini-Hochberg
# thresholds (e.g. 0.05 / 75 for the smallest of ~75 local tests). With 999 the floor (0.001) sits
# above that threshold, so FDR correction could barely ever reject.
PERMUTATIONS = 9999
LISA_CLASSES = ["Hot spot", "Cold spot", "High among low", "Low among high", "Not significant"]


@lru_cache(maxsize=2)
def adjacency(level: str) -> dict:
    raw = json.loads((ASSETS / "adjacency.json").read_text(encoding="utf-8"))[level]
    if level == "area":
        return raw
    return {int(k): [int(x) for x in v] for k, v in raw.items()}


def _weights(level: str, unit_list: list) -> np.ndarray:
    """Row-standardized contiguity matrix restricted to unit_list (units with data)."""
    idx = {u: i for i, u in enumerate(unit_list)}
    w = np.zeros((len(unit_list), len(unit_list)))
    adj = adjacency(level)
    for u, i in idx.items():
        for nb in adj.get(u, []):
            if nb in idx:
                w[i, idx[nb]] = 1.0
    rs = w.sum(axis=1, keepdims=True)
    return np.divide(w, rs, out=np.zeros_like(w), where=rs > 0)


def _prepare(level: str, values: pd.Series):
    v = values.dropna()
    w = _weights(level, v.index.tolist())
    keep = w.sum(axis=1) > 0                      # drop units with no neighbors in the analysis set
    v = v[keep]
    w = _weights(level, v.index.tolist())
    x = v.to_numpy(float)
    sd = x.std() if len(x) else 0.0               # no units with data: callers see n < 8 and stop
    z = (x - x.mean()) / sd if sd > 0 else np.zeros_like(x)
    return v.index, z, w


def global_moran(level: str, values: pd.Series, seed: int = 7) -> tuple[float, float, int]:
    """Moran's I with a two-sided permutation p-value. Returns (I, p, n)."""
    idx, z, w = _prepare(level, values)
    n = len(z)
    if n < 8 or not z.any():
        return np.nan, np.nan, n
    zz = z @ z
    obs = z @ w @ z / zz
    rng = np.random.default_rng(seed)
    zp = rng.permuted(np.tile(z, (PERMUTATIONS, 1)), axis=1)     # each row an independent shuffle
    sims = ((zp @ w.T) * zp).sum(axis=1) / zz                   # z' W z for every shuffle
    p = (np.sum(np.abs(sims - sims.mean()) >= abs(obs - sims.mean())) + 1) / (PERMUTATIONS + 1)
    return float(obs), float(p), n


def local_moran(level: str, values: pd.Series, seed: int = 7) -> pd.DataFrame:
    """LISA with conditional permutation (own value fixed, neighbors drawn from the other units).

    Pseudo p-values are folded (one-sided in the direction observed), as in PySAL. Clusters are declared
    on Benjamini-Hochberg q-values across all units, so ~1 in 20 declared clusters is expected to be a
    false discovery, instead of ~1 in 20 of *all* units. The same random draws are reused for every unit
    (as PySAL's conditional randomization does), which keeps this fast.
    """
    idx, z, w = _prepare(level, values)
    n = len(z)
    if n < 8 or not z.any():
        return pd.DataFrame(columns=["unit", "lisa_i", "lisa_p", "lisa_q", "lisa_class"])
    lag = w @ z
    obs = z * lag
    card = (w > 0).sum(axis=1)
    rng = np.random.default_rng(seed)
    draws = rng.random((PERMUTATIONS, n - 1)).argsort(axis=1)[:, :int(card.max())]   # random k-subsets
    p = np.ones(n)
    for i in range(n):
        others = np.delete(z, i)
        sim = z[i] * others[draws[:, :card[i]]].mean(axis=1)    # row-standardized: lag = mean of neighbors
        extreme = (sim >= obs[i]) if obs[i] >= 0 else (sim <= obs[i])
        p[i] = (extreme.sum() + 1) / (PERMUTATIONS + 1)
    q = bh_fdr(p)
    cls = np.select([(z > 0) & (lag > 0), (z < 0) & (lag < 0), (z > 0) & (lag < 0), (z < 0) & (lag > 0)],
                    LISA_CLASSES[:4], "Not significant")
    cls = np.where(q < FDR_ALPHA, cls, "Not significant")
    return pd.DataFrame({"unit": idx, "lisa_i": obs, "lisa_p": p, "lisa_q": q, "lisa_class": cls})


@lru_cache(maxsize=64)
def lisa_rates(level: str, f: Filters, metric: str = "smoothed") -> tuple[pd.DataFrame, float, float]:
    """LISA classes for the rate metric among units with enough data. Returns (frame, global I, p)."""
    r, _ = unit_rates(level, f)
    vals = r[r.sufficient].set_index("unit")[metric]
    gi, gp, _ = global_moran(level, vals)
    return local_moran(level, vals), gi, gp


def _type_values(c: pd.DataFrame, measure: str) -> pd.Series:
    """The per-unit value that spatial tests use for one violation type: the raw share (its LQ up to a
    constant) or the smoothed per-inspection rate."""
    return c.set_index("unit")["share" if measure == "share" else "smoothed_rate"]


@lru_cache(maxsize=64)
def lisa_category(level: str, f: Filters, category: str, measure: str = "share"
                  ) -> tuple[pd.DataFrame, float, float]:
    """LISA on one violation type, measured as share or per-inspection rate. Returns (frame, global I, p)."""
    c = unit_categories(level, f, measure)
    c = c[(c.violation_category == category) & c.sufficient]
    vals = _type_values(c, measure)
    gi, gp, _ = global_moran(level, vals)
    return local_moran(level, vals), gi, gp


@lru_cache(maxsize=64)
def category_moran(level: str, f: Filters, measure: str = "share") -> pd.DataFrame:
    """Global Moran's I of each violation type (share or per-inspection rate): does it cluster?
    q is the Benjamini-Hochberg q-value across types; sig = clusters (I > 0) with q < FDR_ALPHA."""
    c = unit_categories(level, f, measure)
    c = c[c.sufficient]
    rows = []
    for cat, g in c.groupby("violation_category"):
        i, p, n = global_moran(level, _type_values(g, measure))
        rows.append({"violation_category": cat, "moran_i": i, "p": p, "n": n, "citations": int(g.c.sum())})
    out = pd.DataFrame(rows, columns=["violation_category", "moran_i", "p", "n", "citations"])
    out["q"] = bh_fdr(out.p)
    out["sig"] = out.q.lt(FDR_ALPHA) & out.moran_i.gt(0)
    return out.sort_values("moran_i", ascending=False)


# ---------------------------------------------------------------------------
# Q1 statistics: facility-clustered rates and stratified (Mantel-Haenszel) rate ratios
# ---------------------------------------------------------------------------
Q1_MIN_FACILITIES = 20      # fewer facilities: the level is shown, without a confidence interval
BOOT_REPS = 1000            # facility bootstrap replicates for rate-ratio intervals
STATUS_LABELS = {1: "Active", 7: "Out of business"}   # the only status codes WPRDC documents


def cluster_rates(df: pd.DataFrame, by: list[str], v: str = "violations", n: str = "inspections") -> pd.DataFrame:
    """Violations per inspection for each level of `by`, with a 95% CI that treats facilities as clusters.

    A facility's inspections are not independent (the same kitchen, the same habits), so the standard error
    is the ratio-estimator (linearization) one over facility totals, not a Poisson one over inspections.
    """
    f = df[df[n] > 0].groupby([*by, "facility_id"], dropna=False)[[v, n]].sum().reset_index()
    rows = []
    for key, g in f.groupby(by, dropna=False):
        key = key if isinstance(key, tuple) else (key,)
        V, N, k = float(g[v].sum()), float(g[n].sum()), len(g)
        r = V / N
        se = np.sqrt(k / (k - 1) * ((g[v] - r * g[n]) ** 2).sum()) / N if k > 1 else np.nan
        rows.append({**dict(zip(by, key)), "facilities": k, "inspections": int(N), "violations": int(V),
                     "rate": r, "se": se})
    out = pd.DataFrame(rows)
    out["sufficient"] = out.facilities >= Q1_MIN_FACILITIES
    out["lo"] = np.where(out.sufficient, np.maximum(out.rate - Z95 * out.se, 0), np.nan)
    out["hi"] = np.where(out.sufficient, out.rate + Z95 * out.se, np.nan)
    return out


def mh_rate_ratio(df: pd.DataFrame, exposed: pd.Series, reference: pd.Series,
                  strata=("category_group", "year"), v: str = "violations", n: str = "inspections",
                  seed: int = 7) -> dict:
    """Rate ratio of `exposed` vs `reference` rows compared within strata (same facility group and year).

    Mantel-Haenszel estimator: sum_s a_s N0_s / T_s  /  sum_s b_s N1_s / T_s, where a, b are violations and
    N1, N0 inspections of the exposed and reference rows in stratum s, T = N0 + N1. Strata holding only one
    side drop out. The 95% interval is a facility-cluster bootstrap (Poisson weights per facility).
    Returns rr, lo, hi, p (bootstrap, two-sided), crude ratio, facility counts and `coverage`: the share of
    exposed inspections that sit in strata that also have reference inspections.
    """
    keep = (exposed | reference) & (df[n] > 0)
    d = df[keep]
    x = exposed[keep].to_numpy().astype(int)
    fac, f_idx = np.unique(d.facility_id.to_numpy(), return_inverse=True)
    s_idx = d.groupby(list(strata)).ngroup().to_numpy()
    n_s = int(s_idx.max()) + 1
    col = s_idx * 2 + x
    shape = (len(fac), 2 * n_s)
    mv = sparse.csr_matrix((d[v].to_numpy(float), (f_idx, col)), shape=shape)
    mn = sparse.csr_matrix((d[n].to_numpy(float), (f_idx, col)), shape=shape)

    def mh(vv, nn):
        vv, nn = vv.reshape(*vv.shape[:-1], n_s, 2), nn.reshape(*nn.shape[:-1], n_s, 2)
        t = nn.sum(-1)
        with np.errstate(divide="ignore", invalid="ignore"):
            num = np.nansum(np.where(t > 0, vv[..., 1] * nn[..., 0] / t, 0), -1)
            den = np.nansum(np.where(t > 0, vv[..., 0] * nn[..., 1] / t, 0), -1)
            return num / den

    v0, n0 = np.asarray(mv.sum(0)).ravel(), np.asarray(mn.sum(0)).ravel()
    rr = float(mh(v0, n0))
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(BOOT_REPS // 100):                     # chunks keep the weight matrix small
        w = rng.poisson(1.0, (len(fac), 100)).astype(np.float32)
        boot.append(mh(np.asarray(mv.T @ w).T, np.asarray(mn.T @ w).T))
    boot = np.concatenate(boot)
    boot = boot[np.isfinite(boot) & (boot > 0)]
    lb = np.log(boot)
    p = min(1.0, 2 * min((lb <= 0).mean(), (lb >= 0).mean()) + 1 / (len(lb) + 1))
    vs, ns = v0.reshape(n_s, 2), n0.reshape(n_s, 2)
    both = (ns > 0).all(axis=1)
    return {"rr": rr, "lo": float(np.percentile(boot, 2.5)), "hi": float(np.percentile(boot, 97.5)), "p": p,
            "crude": (vs[:, 1].sum() / ns[:, 1].sum()) / (vs[:, 0].sum() / ns[:, 0].sum()),
            "exposed_facilities": int(d.loc[x == 1, "facility_id"].nunique()),
            "reference_facilities": int(d.loc[x == 0, "facility_id"].nunique()),
            "coverage": float(ns[both, 1].sum() / ns[:, 1].sum())}


@lru_cache(maxsize=1)
def q1_placard_rates() -> pd.DataFrame:
    return cluster_rates(q1_placard(), ["placard_code", "placard"]).sort_values("placard_code")


@lru_cache(maxsize=1)
def q1_enforcement() -> tuple[pd.DataFrame, dict]:
    """Routine violation rate BEFORE a facility's first Consumer Alert or closure, vs facilities never given one."""
    fy = q1_facility_year()
    d = fy.assign(history=fy.first_enforcement.fillna("Never"))
    rates = cluster_rates(d, ["history"], v="pre_violations", n="pre_inspections")
    cmp = mh_rate_ratio(d, fy.first_enforcement.notna(), fy.first_enforcement.isna(),
                        v="pre_violations", n="pre_inspections")
    return rates, cmp


@lru_cache(maxsize=1)
def q1_status() -> tuple[pd.DataFrame, dict]:
    """Rates by current facility status (out of business vs active), and their same-group-and-year ratio."""
    fy = q1_facility_year()
    code = fy.status_code.astype("Int64")
    d = fy.assign(status=code.map(STATUS_LABELS).fillna("Code " + code.astype(str) + " (undocumented)"))
    return cluster_rates(d, ["status_code", "status"]), mh_rate_ratio(d, code.eq(7).fillna(False),
                                                                     code.eq(1).fillna(False))


@lru_cache(maxsize=1)
def q1_nonprofit() -> tuple[pd.DataFrame, pd.DataFrame, dict, dict]:
    """Nonprofit vs for-profit: overall rates, rates within each facility group, the ratio adjusted for
    facility group and year, and the ratio adjusted for facility group only."""
    fy = q1_facility_year()
    d = fy[fy.nonprofit.notna()].copy()
    d["nonprofit"] = d.nonprofit.astype(bool)
    d["owner"] = np.where(d.nonprofit, "Nonprofit", "For-profit")
    return (cluster_rates(d, ["owner"]), cluster_rates(d, ["category_group", "owner"]),
            mh_rate_ratio(d, d.nonprofit, ~d.nonprofit),
            mh_rate_ratio(d, d.nonprofit, ~d.nonprofit, strata=("category_group",)))
