-- Q1 starter mart (owned by the Q1 team; extend freely).
-- Most common violation categories and how often they recur at the same facility.

DROP TABLE IF EXISTS serving.q1_category_summary CASCADE;

CREATE TABLE serving.q1_category_summary AS
WITH per_fac AS (
    SELECT violation_category, facility_id, count(DISTINCT inspection_id) AS inspections_cited
    FROM serving.fact_violation
    GROUP BY 1, 2
)
SELECT v.violation_category,
       count(*)                                          AS violations,
       count(*) FILTER (WHERE v.severity = 'high')       AS v_high,
       count(*) FILTER (WHERE v.severity = 'medium')     AS v_medium,
       count(*) FILTER (WHERE v.severity = 'low')        AS v_low,
       count(*) FILTER (WHERE v.severity = 'unknown')    AS v_unknown,
       count(*) FILTER (WHERE v.is_repeat)               AS repeat_violations,
       (SELECT count(*) FROM per_fac p WHERE p.violation_category = v.violation_category)                AS facilities_cited,
       (SELECT count(*) FROM per_fac p WHERE p.violation_category = v.violation_category
                                         AND p.inspections_cited >= 2)                                AS facilities_cited_2plus
FROM serving.fact_violation v
GROUP BY v.violation_category;
