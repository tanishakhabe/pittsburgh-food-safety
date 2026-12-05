-- Q1: common and recurring violations, and their association with permit status and nonprofit status.
-- Reads the shared dims/facts (00_) and serving.ref_facility_nonprofit (serving/facility_nonprofit.csv).
-- Rates use routine inspections only: complaint visits and re-inspections happen because something is
-- already wrong. Confidence intervals and adjusted comparisons are computed in dashboard/data.py.

DROP TABLE IF EXISTS serving.q1_category_summary, serving.q1_recurrence, serving.q1_placard,
                     serving.q1_facility_year CASCADE;

-- ---------------------------------------------------------------------------
-- q1_category_summary: one row per violation type (Q1a, Q1b).
-- All-purpose counts by severity, routine prevalence, and facilities cited at 2+ inspections.
-- ---------------------------------------------------------------------------
CREATE TABLE serving.q1_category_summary AS
WITH per_fac AS (
    SELECT violation_category, facility_id, count(DISTINCT inspection_id) AS inspections_cited
    FROM serving.fact_violation
    GROUP BY 1, 2
),
fac AS (
    SELECT violation_category,
           count(*)                                         AS facilities_cited,
           count(*) FILTER (WHERE inspections_cited >= 2)   AS facilities_cited_2plus
    FROM per_fac
    GROUP BY 1
)
SELECT v.violation_category,
       count(*)                                                              AS violations,
       count(*) FILTER (WHERE v.severity = 'high')                           AS v_high,
       count(*) FILTER (WHERE v.severity = 'medium')                         AS v_medium,
       count(*) FILTER (WHERE v.severity = 'low')                            AS v_low,
       count(*) FILTER (WHERE v.severity = 'unknown')                        AS v_unknown,
       count(*) FILTER (WHERE v.is_repeat)                                   AS repeat_violations,
       count(*) FILTER (WHERE i.purpose_group = 'Routine')                   AS routine_violations,
       count(DISTINCT v.inspection_id) FILTER (WHERE i.purpose_group = 'Routine') AS routine_inspections_cited,
       (SELECT count(*) FROM serving.fact_inspection WHERE purpose_group = 'Routine') AS routine_inspections,
       max(fac.facilities_cited)                                             AS facilities_cited,
       max(fac.facilities_cited_2plus)                                       AS facilities_cited_2plus
FROM serving.fact_violation v
JOIN serving.fact_inspection i ON i.inspection_id = v.inspection_id
JOIN fac ON fac.violation_category = v.violation_category
GROUP BY v.violation_category;

-- ---------------------------------------------------------------------------
-- q1_recurrence: does a type come back at the facility's NEXT routine inspection (Q1b)?
-- recurrence = cited_again_next / cited_with_next   P(cited at next | cited now)
-- baseline   = cited_with_prev / routine_with_prev   P(cited at an inspection that has a previous one)
-- Their ratio (lift) says how much more likely the type is after being cited than at a typical visit.
-- ---------------------------------------------------------------------------
CREATE TABLE serving.q1_recurrence AS
WITH r AS (
    SELECT inspection_id,
           lead(inspection_id) OVER w AS next_id,
           lag(inspection_id)  OVER w AS prev_id
    FROM serving.fact_inspection
    WHERE purpose_group = 'Routine'
    WINDOW w AS (PARTITION BY facility_id ORDER BY inspection_date, inspection_id)
),
cited AS (SELECT DISTINCT inspection_id, violation_category FROM serving.fact_violation),
followed AS (
    SELECT c.violation_category,
           count(*)                                         AS cited_with_next,
           count(*) FILTER (WHERE nxt.inspection_id IS NOT NULL) AS cited_again_next
    FROM r
    JOIN cited c ON c.inspection_id = r.inspection_id
    LEFT JOIN cited nxt ON nxt.inspection_id = r.next_id AND nxt.violation_category = c.violation_category
    WHERE r.next_id IS NOT NULL
    GROUP BY 1
),
base AS (
    SELECT c.violation_category, count(*) AS cited_with_prev
    FROM r JOIN cited c ON c.inspection_id = r.inspection_id
    WHERE r.prev_id IS NOT NULL
    GROUP BY 1
)
SELECT f.violation_category, f.cited_with_next, f.cited_again_next, b.cited_with_prev,
       (SELECT count(*) FROM r WHERE prev_id IS NOT NULL) AS routine_with_prev
FROM followed f
JOIN base b ON b.violation_category = f.violation_category;

-- ---------------------------------------------------------------------------
-- q1_placard: routine inspections and violations per facility x inspection outcome (Q1c).
-- Facility-level rows so the dashboard can cluster confidence intervals by facility.
-- ---------------------------------------------------------------------------
CREATE TABLE serving.q1_placard AS
SELECT i.facility_id,
       coalesce(i.placard_code, -1)       AS placard_code,
       coalesce(i.placard, 'Not recorded') AS placard,
       count(*)                           AS inspections,
       sum(i.n_violations)                AS violations
FROM serving.fact_inspection i
WHERE i.purpose_group = 'Routine'
GROUP BY 1, 2, 3;

-- ---------------------------------------------------------------------------
-- q1_facility_year: routine inspections and violations per facility x year, with the facility's
-- attributes (Q1c, Q1d). Year rows let comparisons be made within the same facility group AND year.
--   status_code       current operational status (WPRDC: 1 = active, 7 = out of business; others undocumented)
--   nonprofit         from ref_facility_nonprofit; NULL when the facility is not in the 2025 file
--   first_enforcement the facility's first Consumer Alert (placard 2) or closure for a health reason
--                     (Ordered To Close 3, Imminent Hazard 6), at an inspection of any purpose
--   pre_*             routine inspections strictly before that first action (all of them if never)
-- ---------------------------------------------------------------------------
CREATE TABLE serving.q1_facility_year AS
WITH enf AS (
    SELECT DISTINCT ON (facility_id)
           facility_id,
           inspection_date AS first_enforcement_date,
           CASE WHEN placard_code = 2 THEN 'Consumer Alert' ELSE 'Closure' END AS first_enforcement
    FROM serving.fact_inspection
    WHERE placard_code IN (2, 3, 6)
    ORDER BY facility_id, inspection_date, inspection_id
)
SELECT i.facility_id,
       i.year,
       f.category_group,
       f.status_code,
       np.nonprofit,
       e.first_enforcement,
       count(*)                                     AS inspections,
       sum(i.n_violations)                          AS violations,
       count(*) FILTER (WHERE e.first_enforcement_date IS NULL
                           OR i.inspection_date < e.first_enforcement_date)                  AS pre_inspections,
       coalesce(sum(i.n_violations) FILTER (WHERE e.first_enforcement_date IS NULL
                                               OR i.inspection_date < e.first_enforcement_date), 0) AS pre_violations
FROM serving.fact_inspection i
JOIN serving.dim_facility f ON f.facility_id = i.facility_id
LEFT JOIN enf e ON e.facility_id = i.facility_id
LEFT JOIN serving.ref_facility_nonprofit np ON np.facility_id = i.facility_id
WHERE i.purpose_group = 'Routine'
GROUP BY 1, 2, 3, 4, 5, 6;
