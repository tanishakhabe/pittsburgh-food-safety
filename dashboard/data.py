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
               (SELECT count(*) FROM serving.dim_facility WHERE in_city)         AS city_facilities,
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
               q1_category_summary, q2_group_summary, q2_group_category, q2_group_severity,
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

    @classmethod
    def from_inputs(cls, years, routine, severities, groups) -> "Filters":
        lo, hi = year_bounds()
        years = tuple(years) if years else (lo, hi)
        sev = tuple(severities) if severities else tuple(SEV_COLS)
        return cls(years=(int(years[0]), int(years[1])), routine_only=bool(routine),
                   severities=sev, groups=tuple(groups or ()))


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
    """One row per map unit: rates, smoothed rate, CI, funnel flag and rank. Returns (frame, city_rate)."""
    d = _with_unit(_apply(hood_year(), f), level)
    d = d.assign(v=d[[SEV_COLS[s] for s in f.severities]].sum(axis=1))
    agg = d.groupby("unit").agg(inspections=("inspections", "sum"), violations=("v", "sum"),
                                insp_with_high=("insp_with_high", "sum"), v_repeat=("v_repeat", "sum"),
                                v_total=("violations", "sum"))
    out = units(level).merge(agg, left_on="unit", right_index=True, how="left").fillna(
        {"inspections": 0, "violations": 0, "insp_with_high": 0, "v_repeat": 0, "v_total": 0})

    n, v = out.inspections.to_numpy(float), out.violations.to_numpy(float)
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
        out["high_pct"] = np.where(n > 0, 100 * out.insp_with_high / n, np.nan)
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
