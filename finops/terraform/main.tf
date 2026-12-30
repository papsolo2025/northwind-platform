data "aws_caller_identity" "current" {}

locals {
  # Bucket names must be globally unique, so add the account ID.
  prefix = "finops-dp-${data.aws_caller_identity.current.account_id}"

  # One entry per bucket: the secure-bucket module builds each one.
  buckets = {
    # Exports land here unchanged: the source of truth, so keep old versions for 30 days.
    raw = {
      name                               = "${local.prefix}-raw"
      versioning_enabled                 = true
      expiration_days                    = null
      noncurrent_version_expiration_days = 30
      lifecycle_rule_id                  = "expire-old-versions"
    }

    # Clean Parquet tables: rebuildable from raw, so no versioning or expiry.
    # Its lifecycle rule only cleans up failed multipart uploads.
    curated = {
      name                               = "${local.prefix}-curated"
      versioning_enabled                 = false
      expiration_days                    = null
      noncurrent_version_expiration_days = null
      lifecycle_rule_id                  = "abort-incomplete-uploads"
    }

    # Query output is throwaway: delete it after 7 days (storage cost guardrail).
    athena_results = {
      name                               = "${local.prefix}-athena-results"
      versioning_enabled                 = false
      expiration_days                    = 7
      noncurrent_version_expiration_days = null
      lifecycle_rule_id                  = "expire-query-results"
    }
  }
}

# ---------------------------------------------------------------------------
# 1. Budget alert (create this first so nothing surprises you)
# ---------------------------------------------------------------------------
resource "aws_budgets_budget" "project" {
  name         = "finops-data-platform-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Alert when actual spend passes 50% and 100%, and when the forecast passes 100%.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 50
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_email]
  }
}

# ---------------------------------------------------------------------------
# 2. KMS key + S3 buckets (raw, curated, athena-results)
# ---------------------------------------------------------------------------
# Customer-managed KMS key for the FinOps data: billing data is sensitive, so we
# control who can decrypt it (key policy), rotate it, and see every use in CloudTrail.
resource "aws_kms_key" "finops_data" {
  description = "Encrypts FinOps data: raw, curated and Athena query results"

  # New key material every year, automatically; old data stays readable.
  enable_key_rotation = true

  # Learning project: shortest wait if the key is ever scheduled for deletion.
  deletion_window_in_days = 7
}

resource "aws_kms_alias" "finops_data" {
  name          = "alias/finops-data"
  target_key_id = aws_kms_key.finops_data.key_id
}

# Every bucket comes from the secure-bucket module: public access blocked and
# KMS encryption are built in; versioning and expiry are set per bucket above.
# moved.tf maps the old resource addresses to these, so nothing is recreated.
module "bucket" {
  for_each = local.buckets
  source   = "../../modules/secure-bucket"

  name        = each.value.name
  kms_key_arn = aws_kms_key.finops_data.arn

  # Learning project: allow `terraform destroy` to remove buckets with data in them.
  force_destroy = true

  versioning_enabled                 = each.value.versioning_enabled
  expiration_days                    = each.value.expiration_days
  noncurrent_version_expiration_days = each.value.noncurrent_version_expiration_days
  lifecycle_rule_id                  = each.value.lifecycle_rule_id
}

# ---------------------------------------------------------------------------
# 3. Glue Data Catalog database + Athena workgroup
# ---------------------------------------------------------------------------
resource "aws_glue_catalog_database" "finops" {
  name        = "finops"
  description = "FOCUS cost data: raw and curated tables."
}

resource "aws_athena_workgroup" "finops" {
  name          = "finops"
  force_destroy = true

  configuration {
    # Users can't override these settings (enforced guardrail).
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true

    # Cancel any query that would scan more than this (cost guardrail).
    bytes_scanned_cutoff_per_query = var.athena_scan_limit_mb * 1024 * 1024

    result_configuration {
      output_location = "s3://${module.bucket["athena_results"].bucket}/results/"

      # Results are encrypted with the FinOps KMS key, like the buckets.
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.finops_data.arn
      }
    }
  }
}


# A second workgroup, for PIPELINE (ETL) jobs that must choose where their data is written,
# such as the CTAS that builds the curated table.
# The "finops" workgroup stays enforced for people's ad-hoc queries.
#
# Accepted exception (reviewed 2026-12-25; review again by 2027-06-30):
# Trivy AWS-0007 flags that this workgroup isn't enforced. That is deliberate:
# the curated-table CTAS must set its own output location (external_location),
# which an enforced workgroup rejects. Compensating controls: results use the
# FinOps KMS key, every bucket encrypts by default, the scan cap still applies,
# and access will be limited to the pipeline role (Lab 11).
#trivy:ignore:AWS-0007:exp:2027-06-30
resource "aws_athena_workgroup" "finops_etl" {
  name          = "finops-etl"
  force_destroy = true

  configuration {
    # NOT enforced: a query may set its own output location (external_location).
    enforce_workgroup_configuration    = false
    publish_cloudwatch_metrics_enabled = true # pipeline cost visible separately

    # The cost guardrail stays: this limit applies to every query in the workgroup.
    bytes_scanned_cutoff_per_query = var.athena_scan_limit_mb * 1024 * 1024

    # Default place for query results and logs, kept apart from people's results.
    # It's inside the athena-results bucket, so the 7-day clean-up still applies.
    result_configuration {
      output_location = "s3://${module.bucket["athena_results"].bucket}/etl-results/"

      # Results are encrypted with the FinOps KMS key, like the buckets.
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.finops_data.arn
      }
    }
  }
}
