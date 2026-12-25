#!/usr/bin/env bash
# Downloads the FinOps Foundation FOCUS 1.0 sample (10,000 rows: AWS, Azure, Oracle)
# and uploads it unchanged to the raw bucket.
# Run from the finops/ folder AFTER `terraform apply`.
set -euo pipefail

URL="https://raw.githubusercontent.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data/main/FOCUS-1.0/focus_sample_10000.csv"

RAW_BUCKET="$(terraform -chdir=terraform output -raw raw_bucket)"

mkdir -p data
echo "Downloading sample data..."
curl -fsSL "$URL" -o data/focus_sample_10000.csv

echo "Rows (including header): $(wc -l < data/focus_sample_10000.csv)"

echo "Uploading to s3://${RAW_BUCKET}/focus/ ..."
aws s3 cp data/focus_sample_10000.csv "s3://${RAW_BUCKET}/focus/focus_sample_10000.csv"

echo "Done. Next: run sql/01_raw_table.sql in Athena (workgroup: finops)."
