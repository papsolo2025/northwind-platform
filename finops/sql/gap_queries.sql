-- Lab 2: one query per planted gap. Portable SQL: runs in Athena and in DuckDB unchanged.
-- Each query is named with '-- name:' so scripts and tests can run them one by one.
-- In Athena, prefix table names with finops. (the scripts do this for you).

-- name: g01_allocation
-- G01: share of usage cost with an owner tag. Expected: about 45%.
SELECT ROUND(100.0 * SUM(CASE WHEN owner <> 'untagged' THEN effective_cost ELSE 0 END)
             / SUM(effective_cost), 1) AS pct_allocated
FROM northwind_curated
WHERE charge_category = 'Usage';

-- name: g01_unallocated_by_account
-- Where the untagged cost sits: the accounts to chase first.
SELECT sub_account_name,
       ROUND(SUM(effective_cost), 2) AS untagged_cost
FROM northwind_curated
WHERE charge_category = 'Usage' AND owner = 'untagged'
  AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
GROUP BY sub_account_name
ORDER BY untagged_cost DESC
LIMIT 10;

-- name: g04_commitment_coverage
-- G04: share of compute cost covered by Savings Plans or RIs. Expected: 0%.
SELECT ROUND(100.0 * SUM(CASE WHEN commitment_discount_id IS NOT NULL THEN effective_cost ELSE 0 END)
             / SUM(effective_cost), 1) AS pct_covered
FROM northwind_curated
WHERE service_category = 'Compute' AND provider_name = 'AWS';

-- name: g04_commitment_opportunity
-- G04: size a Compute Savings Plan from the steady floor of the latest month.
-- Commit 75% of the lowest daily on-demand compute spend; assumed discount 26% (1-year, no upfront).
WITH daily AS (
  SELECT charge_date, SUM(effective_cost) AS cost
  FROM northwind_curated
  WHERE service_name = 'Amazon Elastic Compute Cloud' AND pricing_category = 'Standard'
    AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
  GROUP BY charge_date
)
SELECT ROUND(MIN(cost) / 24, 2)                      AS floor_usd_per_hour,
       ROUND(0.75 * MIN(cost) / 24, 2)               AS recommended_commit_usd_per_hour,
       ROUND(0.75 * MIN(cost) * 30 * 0.26, 0)        AS est_monthly_saving_usd
FROM daily;

-- name: g10_nonprod_weekend
-- G10: weekend vs weekday daily cost. Prod dips at weekends (about 0.85); non-prod doesn't (about 1.0).
WITH daily AS (
  SELECT environment, charge_date, day_of_week, SUM(effective_cost) AS cost
  FROM northwind_curated
  GROUP BY environment, charge_date, day_of_week
)
SELECT environment,
       ROUND(AVG(CASE WHEN day_of_week >= 6 THEN cost END)
             / AVG(CASE WHEN day_of_week <= 5 THEN cost END), 2) AS weekend_to_weekday_ratio
FROM daily
WHERE environment IN ('prod', 'nonprod')
GROUP BY environment
ORDER BY environment;

-- name: g10_schedule_saving
-- G10: monthly saving if non-prod compute ran 50 of 168 hours a week (office hours).
SELECT ROUND(SUM(effective_cost) * (1 - 50.0 / 168), 0) AS est_monthly_saving_usd
FROM northwind_curated
WHERE environment = 'nonprod' AND service_category = 'Compute'
  AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated);

-- name: g19_nat_to_s3
-- G19: NAT processing cost for traffic going to S3, which a free S3 gateway endpoint would carry.
WITH nat AS (
  SELECT SUM(effective_cost) AS nat_cost
  FROM northwind_curated
  WHERE usage_type = 'NatGateway-Bytes'
    AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
)
SELECT ROUND(nat.nat_cost, 0)                       AS nat_cost_usd,
       ROUND(v.share_of_nat_bytes * 100, 0)         AS pct_bytes_to_s3,
       ROUND(nat.nat_cost * v.share_of_nat_bytes, 0) AS avoidable_usd
FROM nat CROSS JOIN vpc_flow_summary v
WHERE v.destination = 's3';
