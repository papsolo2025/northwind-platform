-- LAYER 2 + 3: STANDARDISED and CURATED
-- Clean the raw strings into proper types, pull team tags out of the JSON,
-- and write the result as Parquet, partitioned by provider.
-- Parquet is columnar and compressed, so queries scan far less data (cheaper and faster).
-- Replace YOUR_CURATED_BUCKET with the curated_bucket value from `terraform output`.
-- Run this in the finops-etl workgroup. The finops workgroup enforces its own output
-- location and rejects external_location (it fails with "centralized output location").

CREATE TABLE finops.focus_curated
WITH (
  format            = 'PARQUET',
  write_compression = 'SNAPPY',
  external_location = 's3://YOUR_CURATED_BUCKET/focus_curated/',
  partitioned_by    = ARRAY['provider_name']
) AS
SELECT
  -- When the charge happened
  TRY_CAST(NULLIF(chargeperiodstart, 'NULL') AS timestamp)              AS charge_period_start,
  date_trunc('month', TRY_CAST(NULLIF(chargeperiodstart, 'NULL') AS timestamp)) AS charge_month,

  -- What it was
  NULLIF(chargecategory, 'NULL')                                        AS charge_category,
  NULLIF(servicecategory, 'NULL')                                       AS service_category,
  NULLIF(servicename, 'NULL')                                           AS service_name,
  NULLIF(regionid, 'NULL')                                              AS region_id,
  NULLIF(subaccountname, 'NULL')                                        AS sub_account_name,
  NULLIF(resourceid, 'NULL')                                            AS resource_id,
  NULLIF(pricingcategory, 'NULL')                                       AS pricing_category,
  NULLIF(commitmentdiscounttype, 'NULL')                                AS commitment_discount_type,

  -- Money: decimals, never floats, for cost data
  TRY_CAST(NULLIF(billedcost, 'NULL')    AS decimal(18, 6))             AS billed_cost,
  TRY_CAST(NULLIF(effectivecost, 'NULL') AS decimal(18, 6))             AS effective_cost,
  TRY_CAST(NULLIF(listcost, 'NULL')      AS decimal(18, 6))             AS list_cost,
  NULLIF(billingcurrency, 'NULL')                                       AS billing_currency,

  -- Allocation: pull tags out of the JSON; missing = 'untagged'
  COALESCE(json_extract_scalar(NULLIF(tags, 'NULL'), '$.business_unit'), 'untagged') AS business_unit,
  COALESCE(json_extract_scalar(NULLIF(tags, 'NULL'), '$.application'),   'untagged') AS application,
  COALESCE(json_extract_scalar(NULLIF(tags, 'NULL'), '$.environment'),   'untagged') AS environment,

  -- Partition column must be LAST in the SELECT
  providername                                                          AS provider_name
FROM finops.focus_raw;
