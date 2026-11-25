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

from dashboard.db import query

ASSETS = Path(__file__).resolve().parent / "assets"
MIN_INSPECTIONS = 30          # below this a unit is shown as "insufficient data"
Z95, Z998 = 1.96, 3.09        # funnel-plot control limits
SEV_COLS = {"high": "v_high", "medium": "v_medium", "low": "v_low", "unknown": "v_unknown"}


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
def facilities() -> pd.DataFrame:
    return query("SELECT * FROM serving.q3_facility WHERE lon IS NOT NULL")


@lru_cache(maxsize=1)
def q1_category_summary() -> pd.DataFrame:
    return query("SELECT * FROM serving.q1_category_summary ORDER BY violations DESC")


@lru_cache(maxsize=1)
def q2_group_summary() -> pd.DataFrame:
    return query("SELECT * FROM serving.q2_group_summary")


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
    for fn in (neighborhoods, geojson, hood_year, hood_category_year, facilities,
               q1_category_summary, q2_group_summary, overview_kpis):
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


def _apply(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    m = df.year.between(*f.years)
    if f.routine_only:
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
    return out, m


def unit_categories(level: str, f: Filters) -> pd.DataFrame:
    """Long frame unit x violation_category: count, share, city share, location quotient, z-score."""
    d = _with_unit(_apply(hood_category_year(), f), level)
    d = d.assign(c=d[[SEV_COLS[s] for s in f.severities]].sum(axis=1))
    t = d.groupby(["unit", "violation_category"], as_index=False).c.sum()
    if t.empty:
        return t.assign(share=[], city_share=[], lq=[], z=[], unit_total=[])
    total = t.c.sum()
    # complete the grid so absent categories count as 0 (matters for under-representation)
    grid = pd.MultiIndex.from_product([t.unit.unique(), t.violation_category.unique()],
                                      names=["unit", "violation_category"])
    t = t.set_index(["unit", "violation_category"]).reindex(grid, fill_value=0).reset_index()
    row = t.groupby("unit").c.transform("sum")
    col = t.groupby("violation_category").c.transform("sum")
    expected = row * col / total
    t["unit_total"] = row
    t["share"] = t.c / row.replace(0, np.nan)
    t["city_share"] = col / total
    t["lq"] = t.share / t.city_share
    denom = np.sqrt(expected * (1 - row / total) * (1 - col / total))
    t["z"] = (t.c - expected) / denom.replace(0, np.nan)      # adjusted standardized residual
    return t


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
PERMUTATIONS = 999
LISA_ALPHA = 0.05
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
    sd = x.std()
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
    zp = np.array([rng.permutation(z) for _ in range(PERMUTATIONS)])
    sims = np.einsum("pi,ij,pj->p", zp, w, zp) / zz
    p = (np.sum(np.abs(sims - sims.mean()) >= abs(obs - sims.mean())) + 1) / (PERMUTATIONS + 1)
    return float(obs), float(p), n


def local_moran(level: str, values: pd.Series, seed: int = 7) -> pd.DataFrame:
    """LISA with conditional permutation (neighbors' values reshuffled, own value fixed)."""
    idx, z, w = _prepare(level, values)
    n = len(z)
    if n < 8 or not z.any():
        return pd.DataFrame(columns=["unit", "lisa_i", "lisa_p", "lisa_class"])
    lag = w @ z
    obs = z * lag
    rng = np.random.default_rng(seed)
    p = np.ones(n)
    for i in range(n):
        k = int((w[i] > 0).sum())
        others = np.delete(z, i)
        draws = rng.random((PERMUTATIONS, n - 1)).argsort(axis=1)[:, :k]
        sim = z[i] * others[draws].mean(axis=1)            # row-standardized: lag = mean of neighbors
        extreme = (sim >= obs[i]) if obs[i] >= 0 else (sim <= obs[i])
        p[i] = (extreme.sum() + 1) / (PERMUTATIONS + 1)
    cls = np.select([(z > 0) & (lag > 0), (z < 0) & (lag < 0), (z > 0) & (lag < 0), (z < 0) & (lag > 0)],
                    LISA_CLASSES[:4], "Not significant")
    cls = np.where(p < LISA_ALPHA, cls, "Not significant")
    return pd.DataFrame({"unit": idx, "lisa_i": obs, "lisa_p": p, "lisa_class": cls})


@lru_cache(maxsize=64)
def lisa_rates(level: str, f: Filters, metric: str = "smoothed") -> tuple[pd.DataFrame, float, float]:
    """LISA classes for the rate metric among units with enough data. Returns (frame, global I, p)."""
    r, _ = unit_rates(level, f)
    vals = r[r.sufficient].set_index("unit")[metric]
    gi, gp, _ = global_moran(level, vals)
    return local_moran(level, vals), gi, gp


@lru_cache(maxsize=64)
def lisa_category(level: str, f: Filters, category: str) -> tuple[pd.DataFrame, float, float]:
    """LISA on each unit's share of one violation type (equivalent to its location quotient)."""
    r, _ = unit_rates(level, f)
    ok = set(r.loc[r.sufficient, "unit"])
    c = unit_categories(level, f)
    vals = c[(c.violation_category == category) & c.unit.isin(ok)].set_index("unit").share
    gi, gp, _ = global_moran(level, vals)
    return local_moran(level, vals), gi, gp


@lru_cache(maxsize=64)
def category_moran(level: str, f: Filters) -> pd.DataFrame:
    """Global Moran's I of each violation type's share: does that type cluster geographically?"""
    r, _ = unit_rates(level, f)
    ok = set(r.loc[r.sufficient, "unit"])
    c = unit_categories(level, f)
    c = c[c.unit.isin(ok)]
    rows = []
    for cat, g in c.groupby("violation_category"):
        i, p, n = global_moran(level, g.set_index("unit").share)
        rows.append({"violation_category": cat, "moran_i": i, "p": p, "n": n, "citations": int(g.c.sum())})
    return pd.DataFrame(rows).sort_values("moran_i", ascending=False)
