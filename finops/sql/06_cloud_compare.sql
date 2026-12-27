-- Lab 5: AWS and Azure side by side. FOCUS makes this one GROUP BY, with no per-cloud mapping.

-- name: cloud_compare
SELECT provider_name, service_category,
       ROUND(SUM(effective_cost), 0) AS effective_cost
FROM northwind_curated
WHERE charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
GROUP BY provider_name, service_category
ORDER BY provider_name, effective_cost DESC;

-- name: showback
-- Monthly showback by owner (team); untagged shows as its own line.
SELECT owner, ROUND(SUM(effective_cost), 0) AS effective_cost
FROM northwind_curated
WHERE charge_month = (SELECT MAX(charge_month) FROM northwind_curated)
GROUP BY owner
ORDER BY effective_cost DESC;

-- name: unit_cost
-- Cost per 1,000 orders, by month: the unit economics trend.
SELECT c.charge_month,
       ROUND(SUM(c.effective_cost), 0)                                      AS spend,
       MAX(o.orders)                                                        AS orders,
       ROUND(SUM(c.effective_cost) / MAX(o.orders) * 1000, 2)               AS cost_per_1000_orders
FROM northwind_curated c
JOIN orders o ON o.month = c.charge_month
GROUP BY c.charge_month
ORDER BY c.charge_month;
