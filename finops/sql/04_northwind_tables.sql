-- Lab 2: Northwind raw and curated tables in Athena.
-- Run the CREATE TABLE ... AS SELECT (northwind_curated) in the finops-etl workgroup: it sets its own
-- external_location, which the enforced finops workgroup does not allow. The external tables can run in either.
-- The curated columns match finops/common/curate.py exactly, so every later query runs
-- unchanged in Athena and locally in DuckDB.
-- Replace YOUR_RAW_BUCKET and YOUR_CURATED_BUCKET with the terraform outputs.

CREATE EXTERNAL TABLE IF NOT EXISTS finops.northwind_raw (
  billingaccountid     string,
  providername         string,
  subaccountid         string,
  subaccountname       string,
  servicename          string,
  servicecategory      string,
  chargecategory       string,
  pricingcategory      string,
  commitmentdiscountid string,
  chargeperiodstart    string,
  chargeperiodend      string,
  billedcost           string,
  effectivecost        string,
  listcost             string,
  billingcurrency      string,
  regionid             string,
  x_usagetype          string,
  tags                 string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
WITH SERDEPROPERTIES ('separatorChar' = ',', 'quoteChar' = '"')
LOCATION 's3://YOUR_RAW_BUCKET/northwind/'
TBLPROPERTIES ('skip.header.line.count' = '1');

CREATE TABLE finops.northwind_curated
WITH (
  format            = 'PARQUET',
  write_compression = 'SNAPPY',
  external_location = 's3://YOUR_CURATED_BUCKET/northwind_curated/',
  partitioned_by    = ARRAY['charge_month']
) AS
SELECT
  CAST(chargeperiodstart AS timestamp)                               AS charge_period_start,
  date(CAST(chargeperiodstart AS timestamp))                         AS charge_date,
  day_of_week(CAST(chargeperiodstart AS timestamp))                  AS day_of_week,   -- 1 = Monday, 7 = Sunday
  providername                                                       AS provider_name,
  subaccountname                                                     AS sub_account_name,
  servicename                                                        AS service_name,
  servicecategory                                                    AS service_category,
  chargecategory                                                     AS charge_category,
  pricingcategory                                                    AS pricing_category,
  NULLIF(commitmentdiscountid, '')                                   AS commitment_discount_id,
  COALESCE(x_usagetype, '')                                          AS usage_type,
  CAST(billedcost AS decimal(18, 6))                                 AS billed_cost,
  CAST(effectivecost AS decimal(18, 6))                              AS effective_cost,
  CAST(listcost AS decimal(18, 6))                                   AS list_cost,
  COALESCE(json_extract_scalar(tags, '$.owner'), 'untagged')         AS owner,
  COALESCE(json_extract_scalar(tags, '$.environment'), 'untagged')   AS environment,
  COALESCE(json_extract_scalar(tags, '$.product'), 'untagged')       AS product,
  date_format(CAST(chargeperiodstart AS timestamp), '%Y-%m')         AS charge_month  -- partition column last
FROM finops.northwind_raw;

-- Small lookup tables, uploaded by the loader next to the bill
CREATE EXTERNAL TABLE IF NOT EXISTS finops.vpc_flow_summary (destination string, share_of_nat_bytes double)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
LOCATION 's3://YOUR_RAW_BUCKET/lookups/vpc_flow_summary/'
TBLPROPERTIES ('skip.header.line.count' = '1');

CREATE EXTERNAL TABLE IF NOT EXISTS finops.orders (month string, orders bigint)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
LOCATION 's3://YOUR_RAW_BUCKET/lookups/orders/'
TBLPROPERTIES ('skip.header.line.count' = '1');
