-- Day 1 queries on the curated table.
-- Expected results (from the 10,000-row sample) are in the comments, so you can
-- check the pipeline is correct: this is your first data quality check.

-- Q1. Data quality: totals by provider
-- Expect roughly: AWS 9,441 rows / billed $112.17 / effective $55.00
--                 Microsoft 491 rows / $34.07 / $41.36
--                 Oracle 68 rows / $5.19 / $5.00
SELECT provider_name,
       COUNT(*)                      AS row_count,
       ROUND(SUM(billed_cost), 2)    AS billed_cost,
       ROUND(SUM(effective_cost), 2) AS effective_cost
FROM finops.focus_curated
GROUP BY provider_name
ORDER BY billed_cost DESC;

-- Q2. Why billed and effective cost differ: look by charge category
-- Expect: Usage $246.81 billed vs $197.36 effective; Credit about -$100.
-- (Effective cost spreads commitment purchases over the period: the amortised view.)
SELECT charge_category,
       COUNT(*)                      AS row_count,
       ROUND(SUM(billed_cost), 2)    AS billed_cost,
       ROUND(SUM(effective_cost), 2) AS effective_cost
FROM finops.focus_curated
GROUP BY charge_category
ORDER BY billed_cost DESC;

-- Q3. Top 5 services by effective cost (AWS and Azure side by side)
-- Expect EC2 first (about $47), then Azure Virtual Machines and Azure SQL Database.
SELECT provider_name,
       service_name,
       ROUND(SUM(effective_cost), 2) AS effective_cost
FROM finops.focus_curated
GROUP BY provider_name, service_name
ORDER BY effective_cost DESC
LIMIT 5;

-- Q4. Allocation: share of usage cost with no business_unit tag
-- Expect about 21% untagged.
SELECT ROUND(
         100.0 * SUM(CASE WHEN business_unit = 'untagged' THEN effective_cost ELSE 0 END)
               / SUM(effective_cost), 1) AS untagged_pct
FROM finops.focus_curated
WHERE charge_category = 'Usage';

-- Q5. Showback: cost by business unit and environment
SELECT business_unit,
       environment,
       ROUND(SUM(effective_cost), 2) AS effective_cost
FROM finops.focus_curated
WHERE charge_category = 'Usage'
GROUP BY business_unit, environment
ORDER BY effective_cost DESC
LIMIT 20;
