-- Shared serving layer: dimensions and facts used by every research question.
-- Built from staging.* only. Rebuilt from scratch by serving/build_serving.py
-- (which first loads serving.ref_category_group and serving.ref_area_group from the CSVs).

DROP TABLE IF EXISTS serving.fact_violation, serving.fact_inspection,
                     serving.dim_facility, serving.dim_neighborhood CASCADE;

-- ---------------------------------------------------------------------------
-- dim_neighborhood: the 90 City of Pittsburgh neighborhoods + named area groups
-- ---------------------------------------------------------------------------
CREATE TABLE serving.dim_neighborhood AS
SELECT n.neighborhood_id,
       n.neighborhood,
       n.hood_no,
       n.sector,
       n.dpw_division,
       n.sq_miles,
       coalesce(a.area_group, 'Unassigned')        AS area_group,
       ST_X(ST_PointOnSurface(n.geom))              AS label_lon,
       ST_Y(ST_PointOnSurface(n.geom))              AS label_lat
FROM staging.neighborhoods n
LEFT JOIN serving.ref_area_group a ON a.neighborhood = n.neighborhood;

ALTER TABLE serving.dim_neighborhood ADD PRIMARY KEY (neighborhood_id);

-- ---------------------------------------------------------------------------
-- dim_facility: one row per facility, with category group, proxies and the
-- neighborhood assignment (spatial join done ONCE here, never in the dashboard)
-- ---------------------------------------------------------------------------
CREATE TABLE serving.dim_facility AS
SELECT f.facility_id,
       f.facility_name,
       concat_ws(' ', f.street_number, f.street)               AS address,
       f.city,
       f.zip,
       f.municipality,
       f.category_code,
       coalesce(g.category_label, f.category)                  AS category,
       coalesce(g.category_group, 'Other')                     AS category_group,
       coalesce(g.category_label, f.category) ~* 'chain'       AS is_chain,
       coalesce(g.category_label, f.category) ~* 'with liquor|bar only' AS serves_liquor,
       coalesce(g.category_label, f.category) ~* 'exempt'      AS is_fee_exempt,   -- nonprofit proxy (no nonprofit field in source)
       f.status_code,
       f.business_start_date,
       f.business_close_date,
       ST_X(f.geom)                                            AS lon,
       ST_Y(f.geom)                                            AS lat,
       nb.neighborhood_id,
       nb.neighborhood,
       nb.neighborhood_id IS NOT NULL                          AS in_city
FROM staging.facilities f
LEFT JOIN serving.ref_category_group g ON g.category_code = f.category_code
LEFT JOIN LATERAL (
    SELECT n.neighborhood_id, n.neighborhood
    FROM staging.neighborhoods n
    WHERE f.geom IS NOT NULL AND ST_Contains(n.geom, f.geom)
    ORDER BY n.neighborhood_id
    LIMIT 1
) nb ON true;

ALTER TABLE serving.dim_facility ADD PRIMARY KEY (facility_id);
CREATE INDEX dim_facility_hood_idx ON serving.dim_facility (neighborhood_id);

-- ---------------------------------------------------------------------------
-- fact_violation: one row per cited violation (rating = 'V' only; 'N' rows are
-- excluded until the team confirms what 'N' means, see docs/DASHBOARD_PLAN.md)
-- ---------------------------------------------------------------------------
CREATE TABLE serving.fact_violation AS
WITH insp AS (
    SELECT inspection_id, facility_id, inspection_date,
           lag(inspection_id) OVER (PARTITION BY facility_id
                                    ORDER BY inspection_date, inspection_id) AS prev_inspection_id
    FROM staging.inspections
)
SELECT v.violation_id,
       v.inspection_id,
       i.facility_id,
       i.inspection_date,
       extract(year FROM i.inspection_date)::int  AS year,
       v.violation_category,
       v.severity,
       EXISTS (SELECT 1 FROM staging.violations p
               WHERE p.inspection_id = i.prev_inspection_id
                 AND p.violation_category = v.violation_category
                 AND p.rating = 'V')               AS is_repeat
FROM staging.violations v
JOIN insp i ON i.inspection_id = v.inspection_id
WHERE v.rating = 'V';

ALTER TABLE serving.fact_violation ADD PRIMARY KEY (violation_id);
CREATE INDEX fact_violation_insp_idx ON serving.fact_violation (inspection_id);
CREATE INDEX fact_violation_fac_idx  ON serving.fact_violation (facility_id);

-- ---------------------------------------------------------------------------
-- fact_inspection: one row per inspection with purpose group, outcome flags
-- and violation counts by severity
-- ---------------------------------------------------------------------------
CREATE TABLE serving.fact_inspection AS
WITH vc AS (
    SELECT inspection_id,
           count(*)                                    AS n_violations,
           count(*) FILTER (WHERE severity = 'high')   AS n_high,
           count(*) FILTER (WHERE severity = 'medium') AS n_medium,
           count(*) FILTER (WHERE severity = 'low')    AS n_low,
           count(*) FILTER (WHERE severity = 'unknown') AS n_unknown,
           count(*) FILTER (WHERE is_repeat)           AS n_repeat
    FROM serving.fact_violation
    GROUP BY inspection_id
)
SELECT i.inspection_id,
       i.facility_id,
       i.inspection_date,
       extract(year FROM i.inspection_date)::int AS year,
       i.purpose,
       -- order matters: a problem-triggered visit is not routine even if also tagged "Initial"
       CASE WHEN i.purpose ~* 'covid'                 THEN 'COVID-19'
            WHEN i.purpose ~* 'foodborne'             THEN 'Foodborne illness'
            WHEN i.purpose ~* 'complaint'             THEN 'Complaint'
            WHEN i.purpose ~* 'reinspection'          THEN 'Reinspection'
            WHEN i.purpose ~* 'new facility'          THEN 'New facility'
            WHEN i.purpose ~* 'service request|remodel|administrative|consultation|owner requested'
                                                      THEN 'Other'
            WHEN i.purpose ~* 'initial|fish fry'      THEN 'Routine'
            ELSE 'Other' END                          AS purpose_group,
       i.placard_code,
       i.placard,
       i.placard_code = 4                             AS is_permit_denied,
       i.placard_code = 2                             AS is_consumer_alert,
       i.placard_code IN (3, 5, 6, 7)                 AS is_closure,
       i.duration_minutes,
       coalesce(vc.n_violations, 0)                   AS n_violations,
       coalesce(vc.n_high, 0)                         AS n_high,
       coalesce(vc.n_medium, 0)                       AS n_medium,
       coalesce(vc.n_low, 0)                          AS n_low,
       coalesce(vc.n_unknown, 0)                      AS n_unknown,
       coalesce(vc.n_repeat, 0)                       AS n_repeat
FROM staging.inspections i
LEFT JOIN vc ON vc.inspection_id = i.inspection_id;

ALTER TABLE serving.fact_inspection ADD PRIMARY KEY (inspection_id);
ALTER TABLE serving.fact_inspection ADD CONSTRAINT fact_inspection_facility_fk
    FOREIGN KEY (facility_id) REFERENCES serving.dim_facility;
CREATE INDEX fact_inspection_fac_idx ON serving.fact_inspection (facility_id);
ALTER TABLE serving.fact_violation ADD CONSTRAINT fact_violation_inspection_fk
    FOREIGN KEY (inspection_id) REFERENCES serving.fact_inspection;
