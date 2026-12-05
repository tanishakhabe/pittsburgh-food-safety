-- Q2 starter mart (owned by the Q2 team; extend freely).
-- Violation rates by facility group. Group mapping lives in serving/category_groups.csv.

DROP TABLE IF EXISTS serving.q2_group_summary CASCADE;

CREATE TABLE serving.q2_group_summary AS
SELECT f.category_group,
       count(DISTINCT f.facility_id)                       AS facilities,
       count(*)                                            AS inspections,
       count(*) FILTER (WHERE i.purpose_group = 'Routine') AS routine_inspections,
       sum(i.n_violations)                                 AS violations,
       sum(i.n_violations) FILTER (WHERE i.purpose_group = 'Routine') AS routine_violations,
       sum(i.n_high)                                       AS v_high,
       count(*) FILTER (WHERE i.n_high > 0)                AS insp_with_high
FROM serving.fact_inspection i
JOIN serving.dim_facility f ON f.facility_id = i.facility_id
GROUP BY f.category_group;

DROP TABLE IF EXISTS serving.q2_group_category CASCADE;

CREATE TABLE serving.q2_group_category AS
WITH routine_category_counts AS 
(
    SELECT
    f.category_group, v.violation_category, COUNT(*) AS violation_count
    FROM serving.fact_violation AS v
    JOIN serving.fact_inspection AS i
    ON v.inspection_id = i.inspection_id
    JOIN serving.dim_facility AS df
    ON i.facility_id = df.dim_facility
    WHERE i.purpose_group = 'Routine'
    GROUP BY df.facility_group, v.violation_category
), 

group_totals AS
(
    SELECT category_group,
    violation_category,
    violation_count,
    SUM(violation_count) 
    OVER (PARTITION BY )
)