#!/usr/bin/env bash
# Lab 2: generate the Northwind bill and upload it to the raw bucket, unchanged.
# Run from the repository root. The raw bucket name comes from the Terraform output
# (it contains the account ID, so it is never written into the repository).
# Set RAW_BUCKET to override the lookup.
set -euo pipefail

RAW_BUCKET="${RAW_BUCKET:-$(terraform -chdir=finops/terraform output -raw raw_bucket)}"
: "${RAW_BUCKET:?Could not find the raw bucket. Run terraform -chdir=finops/terraform init, or set RAW_BUCKET.}"

python finops/generator/generate_northwind.py --config finops/generator/northwind_config.yaml --out data/northwind

aws s3 sync data/northwind/ "s3://${RAW_BUCKET}/northwind/" --exclude "*" --include "northwind_focus_*.csv"
aws s3 cp data/northwind/vpc_flow_summary.csv "s3://${RAW_BUCKET}/lookups/vpc_flow_summary/vpc_flow_summary.csv"
aws s3 cp data/northwind/orders.csv           "s3://${RAW_BUCKET}/lookups/orders/orders.csv"
aws s3 cp data/northwind/control_totals.json  "s3://${RAW_BUCKET}/control/control_totals.json"

echo "Uploaded. Next: python finops/scripts/run_athena_sql.py finops/sql/04_northwind_tables.sql --workgroup finops-etl --rebuild northwind_curated"
