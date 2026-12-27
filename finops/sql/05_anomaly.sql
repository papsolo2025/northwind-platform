-- Lab 5: daily anomalies. A day is flagged only if it is more than 30% AND more than $300
-- above that account-and-service's average for the previous 28 days. AND, not OR: the % alone
-- flags tiny services; the $ alone flags big ones growing normally.

-- name: anomalies
WITH daily AS (
  SELECT sub_account_name, service_name, charge_date, SUM(effective_cost) AS cost
  FROM northwind_curated
  GROUP BY sub_account_name, service_name, charge_date
), scored AS (
  SELECT *,
         AVG(cost) OVER (PARTITION BY sub_account_name, service_name ORDER BY charge_date
                         ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING) AS baseline,
         COUNT(*)  OVER (PARTITION BY sub_account_name, service_name ORDER BY charge_date
                         ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING) AS history_days
  FROM daily
)
SELECT sub_account_name, service_name, charge_date,
       ROUND(cost, 2) AS cost, ROUND(baseline, 2) AS baseline,
       ROUND(100.0 * (cost - baseline) / baseline, 0) AS pct_above
FROM scored
WHERE history_days >= 14
  AND cost > baseline * 1.30
  AND cost - baseline > 300
ORDER BY charge_date, sub_account_name;
