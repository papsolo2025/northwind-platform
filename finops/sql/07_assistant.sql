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
