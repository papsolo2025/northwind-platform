#!/usr/bin/env bash
# Lab 2: generate the Northwind bill and upload it to the raw bucket, unchanged.
# Run from the repository root. Needs the raw bucket name from HCP Terraform outputs.
set -euo pipefail

RAW_BUCKET="${RAW_BUCKET:?Set RAW_BUCKET to the raw_bucket output of the northwind-finops workspace}"

python finops/generator/generate_northwind.py --config finops/generator/northwind_config.yaml --out data/northwind

aws s3 sync data/northwind/ "s3://${RAW_BUCKET}/northwind/" --exclude "*" --include "northwind_focus_*.csv"
aws s3 cp data/northwind/vpc_flow_summary.csv "s3://${RAW_BUCKET}/lookups/vpc_flow_summary/vpc_flow_summary.csv"
aws s3 cp data/northwind/orders.csv           "s3://${RAW_BUCKET}/lookups/orders/orders.csv"
aws s3 cp data/northwind/control_totals.json  "s3://${RAW_BUCKET}/control/control_totals.json"

echo "Uploaded. Next: run finops/sql/04_northwind_tables.sql in Athena (the CTAS in workgroup finops-etl)."
