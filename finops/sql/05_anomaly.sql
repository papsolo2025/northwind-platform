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

-- name: control_chart
-- Lab 5e: a control chart for each account and service. A day is out of control when it is
-- more than 3 standard deviations above the average of up to 20 earlier days of the same
-- type (weekdays against weekdays, weekends against weekends, so the weekend dip isn't an
-- alarm), with at least 8 days of history, and more than $300 above that average. The
-- assistant groups, routes and explains these; the limits come from finops/anomaly_rules.yaml.
WITH daily AS (
  SELECT sub_account_name, service_name, charge_date,
         CASE WHEN day_of_week >= 6 THEN 'weekend' ELSE 'weekday' END AS day_type,
         SUM(effective_cost) AS cost
  FROM northwind_curated
  GROUP BY sub_account_name, service_name, charge_date,
           CASE WHEN day_of_week >= 6 THEN 'weekend' ELSE 'weekday' END
), scored AS (
  SELECT *,
         AVG(cost)         OVER (PARTITION BY sub_account_name, service_name, day_type ORDER BY charge_date
                                  ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS baseline,
         STDDEV_SAMP(cost) OVER (PARTITION BY sub_account_name, service_name, day_type ORDER BY charge_date
                                  ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS sd,
         COUNT(*)          OVER (PARTITION BY sub_account_name, service_name, day_type ORDER BY charge_date
                                  ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS history_days
  FROM daily
)
SELECT sub_account_name, service_name, charge_date, day_type,
       ROUND(cost, 2)                               AS cost,
       ROUND(baseline, 2)                           AS baseline,
       ROUND(baseline + 3 * sd, 2)                  AS upper_control_limit,
       ROUND((cost - baseline) / NULLIF(sd, 0), 1)  AS sigmas_above
FROM scored
WHERE history_days >= 8
  AND cost > baseline + 3 * sd
  AND cost - baseline > 300
ORDER BY charge_date, sub_account_name, service_name;

-- name: account_owner
-- Lab 5e: who to route an account's alerts to: the owner tag carrying the most cost in it.
WITH by_owner AS (
  SELECT sub_account_name, owner, SUM(effective_cost) AS cost
  FROM northwind_curated
  WHERE owner <> 'untagged'
  GROUP BY sub_account_name, owner
), ranked AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY sub_account_name ORDER BY cost DESC, owner) AS rn
  FROM by_owner
)
SELECT sub_account_name, owner FROM ranked WHERE rn = 1 ORDER BY sub_account_name;
