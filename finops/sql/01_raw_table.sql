-- LAYER 1: RAW
-- An Athena table over the CSV exactly as it landed in S3.
-- Every column is a string here; we clean and convert types in layer 2.
-- Replace YOUR_RAW_BUCKET with the raw_bucket value from `terraform output`.

CREATE EXTERNAL TABLE IF NOT EXISTS finops.focus_raw (
  availabilityzone            string,
  billedcost                  string,
  billingaccountid            string,
  billingaccountname          string,
  billingcurrency             string,
  billingperiodend            string,
  billingperiodstart          string,
  chargecategory              string,
  chargeclass                 string,
  chargedescription           string,
  chargefrequency             string,
  chargeperiodend             string,
  chargeperiodstart           string,
  commitmentdiscountcategory  string,
  commitmentdiscountid        string,
  commitmentdiscountname      string,
  commitmentdiscountstatus    string,
  commitmentdiscounttype      string,
  consumedquantity            string,
  consumedunit                string,
  contractedcost              string,
  contractedunitprice         string,
  effectivecost               string,
  invoiceissuername           string,
  listcost                    string,
  listunitprice               string,
  pricingcategory             string,
  pricingquantity             string,
  pricingunit                 string,
  providername                string,
  publishername               string,
  regionid                    string,
  regionname                  string,
  resourceid                  string,
  resourcename                string,
  resourcetype                string,
  servicecategory             string,
  id                          string,
  servicename                 string,
  skuid                       string,
  skupriceid                  string,
  subaccountid                string,
  subaccountname              string,
  tags                        string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
WITH SERDEPROPERTIES ('separatorChar' = ',', 'quoteChar' = '"')
LOCATION 's3://YOUR_RAW_BUCKET/focus/'
TBLPROPERTIES ('skip.header.line.count' = '1');

-- Quick check: should return 10000
SELECT COUNT(*) AS row_count FROM finops.focus_raw;
