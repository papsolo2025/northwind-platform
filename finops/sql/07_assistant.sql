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
