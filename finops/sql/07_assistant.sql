-- Lab 3: queries used only by the FinOps assistant. Portable SQL: runs in Athena and in DuckDB unchanged.

-- name: monthly_spend
-- Spend by month and cloud: the first question most people ask.
SELECT charge_month, provider_name,
       ROUND(SUM(billed_cost), 0)    AS billed_cost,
       ROUND(SUM(effective_cost), 0) AS effective_cost
FROM northwind_curated
GROUP BY charge_month, provider_name
ORDER BY charge_month, provider_name;

-- name: spend_by_team
-- Effective spend by owner tag and month: actuals for budget vs actual. Untagged shows as its own line.
SELECT charge_month, owner,
       ROUND(SUM(effective_cost), 0) AS effective_cost
FROM northwind_curated
GROUP BY charge_month, owner
ORDER BY charge_month, owner;

-- name: pareto_by_service
-- Pareto (80/20): latest month's effective cost by service, largest first, with the running share.
WITH cost AS (
  SELECT service_name AS item, SUM(effective_cost) AS cost
  FROM northwind_curated
  WHERE charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
  GROUP BY service_name
)
SELECT item,
       ROUND(cost, 0) AS cost,
       ROUND(100.0 * cost / SUM(cost) OVER (), 1) AS pct_of_total,
       ROUND(100.0 * SUM(cost) OVER (ORDER BY cost DESC, item ROWS UNBOUNDED PRECEDING)
             / SUM(cost) OVER (), 1) AS cumulative_pct
FROM cost
ORDER BY cost DESC, item;

-- name: pareto_by_account
-- Pareto (80/20): latest month's effective cost by account, largest first, with the running share.
WITH cost AS (
  SELECT sub_account_name AS item, SUM(effective_cost) AS cost
  FROM northwind_curated
  WHERE charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
  GROUP BY sub_account_name
)
SELECT item,
       ROUND(cost, 0) AS cost,
       ROUND(100.0 * cost / SUM(cost) OVER (), 1) AS pct_of_total,
       ROUND(100.0 * SUM(cost) OVER (ORDER BY cost DESC, item ROWS UNBOUNDED PRECEDING)
             / SUM(cost) OVER (), 1) AS cumulative_pct
FROM cost
ORDER BY cost DESC, item;

-- name: commitment_utilization
-- Lab 5d: each reservation or Savings Plan in the latest month. Used = cost of the usage it
-- covered; unused = commitment paid for with nothing running on it; on_demand_equivalent = what
-- the covered usage would have cost without it.
SELECT commitment_discount_id,
       provider_name,
       service_name,
       sub_account_name,
       MAX(split_part(usage_type, ':', 2))                                                   AS family,
       ROUND(SUM(CASE WHEN usage_type NOT LIKE 'UnusedCommitment:%' THEN effective_cost ELSE 0 END), 2) AS used_cost,
       ROUND(SUM(CASE WHEN usage_type LIKE 'UnusedCommitment:%' THEN effective_cost ELSE 0 END), 2)     AS unused_cost,
       ROUND(SUM(CASE WHEN usage_type NOT LIKE 'UnusedCommitment:%' THEN list_cost ELSE 0 END), 2)      AS on_demand_equivalent,
       MAX(charge_date)                                                                      AS last_charge_date
FROM northwind_curated
WHERE commitment_discount_id IS NOT NULL
  AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
GROUP BY commitment_discount_id, provider_name, service_name, sub_account_name
ORDER BY commitment_discount_id;

-- name: coverage_by_family
-- Lab 5d: commitment coverage by compute and database family in the latest month: the share of
-- on-demand-equivalent cost that a reservation or Savings Plan covered.
SELECT provider_name,
       service_name,
       split_part(usage_type, ':', 2)                                                   AS family,
       ROUND(SUM(list_cost), 2)                                                         AS on_demand_equivalent,
       ROUND(SUM(CASE WHEN commitment_discount_id IS NOT NULL THEN list_cost ELSE 0 END), 2) AS covered,
       ROUND(100.0 * SUM(CASE WHEN commitment_discount_id IS NOT NULL THEN list_cost ELSE 0 END)
             / SUM(list_cost), 1)                                                       AS coverage_pct
FROM northwind_curated
WHERE usage_type LIKE '%:%'
  AND usage_type NOT LIKE 'InvokeModel:%'
  AND usage_type NOT LIKE 'UnusedCommitment:%'
  AND charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
GROUP BY provider_name, service_name, split_part(usage_type, ':', 2)
ORDER BY on_demand_equivalent DESC;

-- name: spend_by_product
-- Effective spend by product tag and month, for product-level forecasts. Untagged is its own line.
SELECT charge_month, product,
       ROUND(SUM(effective_cost), 0) AS effective_cost
FROM northwind_curated
GROUP BY charge_month, product
ORDER BY charge_month, product;

-- name: ai_spend
-- FinOps for AI: Amazon Bedrock spend by month, team (owner tag) and model.
SELECT charge_month,
       owner,
       split_part(usage_type, ':', 2) AS model,
       ROUND(SUM(effective_cost), 2)  AS effective_cost
FROM northwind_curated
WHERE service_name = 'Amazon Bedrock'
GROUP BY charge_month, owner, split_part(usage_type, ':', 2)
ORDER BY charge_month, owner, model;
