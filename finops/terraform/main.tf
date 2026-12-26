data "aws_caller_identity" "current" {}

locals {
  # Bucket names must be globally unique, so add the account ID.
  prefix = "finops-dp-${data.aws_caller_identity.current.account_id}"

  buckets = {
    raw            = "${local.prefix}-raw"            # exports land here unchanged
    curated        = "${local.prefix}-curated"        # clean Parquet tables
    athena_results = "${local.prefix}-athena-results" # query output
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
# 2. S3 buckets: raw, curated, athena-results
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "this" {
  for_each = local.buckets
  bucket   = each.value

  # Learning project: allow `terraform destroy` to remove buckets with data in them.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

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

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.finops_data.arn
    }

    # S3 Bucket Keys: S3 reuses a short-lived data key instead of calling KMS
    # for every object, which cuts KMS request charges sharply.
    bucket_key_enabled = true
  }
}

# Query results are throwaway: delete them after 7 days (storage cost guardrail).
resource "aws_s3_bucket_lifecycle_configuration" "athena_results" {
  bucket = aws_s3_bucket.this["athena_results"].id

  rule {
    id     = "expire-query-results"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

# The raw bucket is the source of truth (the original billing exports), and nothing
# can rebuild it, so keep previous versions if a file is overwritten or deleted.
# Only raw: curated can be rebuilt from raw, and athena-results is temporary.
resource "aws_s3_bucket_versioning" "raw" {
  bucket = aws_s3_bucket.this["raw"].id

  versioning_configuration {
    status = "Enabled"
  }
}

# Keep the safety net, but cap its cost: old versions are deleted after 30 days.
resource "aws_s3_bucket_lifecycle_configuration" "raw" {
  bucket = aws_s3_bucket.this["raw"].id

  # Versioning must be on before rules about old (noncurrent) versions apply.
  depends_on = [aws_s3_bucket_versioning.raw]

  rule {
    id     = "expire-old-versions"
    status = "Enabled"

    filter {}

    # Delete a version 30 days after it stops being the current one.
    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    # Remove "deleted" markers once no versions are left behind them.
    expiration {
      expired_object_delete_marker = true
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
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
      output_location = "s3://${aws_s3_bucket.this["athena_results"].bucket}/results/"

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
      output_location = "s3://${aws_s3_bucket.this["athena_results"].bucket}/etl-results/"

      # Results are encrypted with the FinOps KMS key, like the buckets.
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.finops_data.arn
      }
    }
  }
}
