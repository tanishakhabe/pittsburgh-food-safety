-- Q3 marts: neighborhood-level aggregates at a grain small enough for the dashboard
-- to hold in memory and re-filter instantly (year x purpose x facility group).
-- Rates, smoothing, location quotients and z-scores are computed in the dashboard
-- from these counts so they always respect the selected filters.

DROP TABLE IF EXISTS serving.q3_hood_year, serving.q3_hood_category_year, serving.q3_facility CASCADE;

-- Inspections and violation counts per neighborhood x year x purpose group x facility group
CREATE TABLE serving.q3_hood_year AS
SELECT f.neighborhood_id,
       i.year,
       i.purpose_group,
       f.category_group,
       count(*)                                  AS inspections,
       count(DISTINCT i.facility_id)             AS facilities_inspected,
       sum(i.n_violations)                       AS violations,
       sum(i.n_violations ^ 2)::bigint           AS v_sq,          -- for the per-inspection dispersion index
       sum(i.n_high)                             AS v_high,
       sum(i.n_medium)                           AS v_medium,
       sum(i.n_low)                              AS v_low,
       sum(i.n_unknown)                          AS v_unknown,
       sum(i.n_repeat)                           AS v_repeat,
       count(*) FILTER (WHERE i.n_high > 0)      AS insp_with_high,
       count(*) FILTER (WHERE i.n_violations = 0) AS insp_clean
FROM serving.fact_inspection i
JOIN serving.dim_facility f ON f.facility_id = i.facility_id
WHERE f.in_city
GROUP BY 1, 2, 3, 4;

CREATE INDEX q3_hood_year_idx ON serving.q3_hood_year (neighborhood_id, year);

-- Violation counts per neighborhood x violation category x year x purpose x facility group
CREATE TABLE serving.q3_hood_category_year AS
SELECT f.neighborhood_id,
       v.year,
       i.purpose_group,
       f.category_group,
       v.violation_category,
       count(*)                                     AS violations,
       count(*) FILTER (WHERE v.severity = 'high')   AS v_high,
       count(*) FILTER (WHERE v.severity = 'medium') AS v_medium,
       count(*) FILTER (WHERE v.severity = 'low')    AS v_low,
       count(*) FILTER (WHERE v.severity = 'unknown') AS v_unknown,
       count(*) FILTER (WHERE v.is_repeat)           AS v_repeat
FROM serving.fact_violation v
JOIN serving.fact_inspection i ON i.inspection_id = v.inspection_id
JOIN serving.dim_facility f    ON f.facility_id = v.facility_id
WHERE f.in_city
GROUP BY 1, 2, 3, 4, 5;

CREATE INDEX q3_hood_cat_idx ON serving.q3_hood_category_year (neighborhood_id);

-- Facility-level summary for the map's facility-points layer (city facilities only)
CREATE TABLE serving.q3_facility AS
SELECT f.facility_id,
       f.facility_name,
       f.address,
       f.category,
       f.category_group,
       f.neighborhood_id,
       f.lon,
       f.lat,
       count(i.inspection_id)                                  AS inspections,
       coalesce(sum(i.n_violations), 0)                        AS violations,
       coalesce(sum(i.n_high), 0)                              AS v_high,
       max(i.inspection_date)                                  AS last_inspection
FROM serving.dim_facility f
LEFT JOIN serving.fact_inspection i ON i.facility_id = f.facility_id
WHERE f.in_city
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8;

ALTER TABLE serving.q3_facility ADD PRIMARY KEY (facility_id);
