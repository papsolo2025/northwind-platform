# A private S3 bucket that is secure by default:
# all public access blocked, every object encrypted with a customer-managed KMS key,
# and optional versioning and lifecycle rules.

resource "aws_s3_bucket" "this" {
  # S3 bucket names are global across all AWS accounts, so callers pass a
  # unique name (Northwind adds the account ID as a prefix).
  bucket = var.name

  # true lets `terraform destroy` delete the bucket even when it still holds
  # objects, which deletes the data too, including old versions. Defaults to
  # false; set true only for throwaway or non-production environments, never for
  # production data.
  force_destroy = var.force_destroy
}

resource "aws_s3_bucket_public_access_block" "this" {
  bucket = aws_s3_bucket.this.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  bucket = aws_s3_bucket.this.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }

    # S3 Bucket Keys: far fewer KMS calls, so lower KMS cost.
    bucket_key_enabled = true
  }
}

# Created only when versioning is asked for.
resource "aws_s3_bucket_versioning" "this" {
  count  = var.versioning_enabled ? 1 : 0
  bucket = aws_s3_bucket.this.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Every bucket gets a lifecycle rule: failed multipart uploads leave hidden parts
# that are billed until deleted, so they're always cleaned up. Expiry rules are
# added only where a bucket asks for them.
resource "aws_s3_bucket_lifecycle_configuration" "this" {
  bucket = aws_s3_bucket.this.id

  # Versioning must be on before rules about old versions apply.
  depends_on = [aws_s3_bucket_versioning.this]

  rule {
    id     = var.lifecycle_rule_id
    status = "Enabled"

    filter {}

    # Either expire current objects after N days, or (for versioned buckets)
    # remove delete markers once no versions are left behind them.
    dynamic "expiration" {
      for_each = var.expiration_days != null ? [{ days = var.expiration_days, marker = tobool(null) }] : (
        var.noncurrent_version_expiration_days != null ? [{ days = tonumber(null), marker = true }] : []
      )
      content {
        days                         = expiration.value.days
        expired_object_delete_marker = expiration.value.marker
      }
    }

    dynamic "noncurrent_version_expiration" {
      for_each = var.noncurrent_version_expiration_days != null ? [var.noncurrent_version_expiration_days] : []
      content {
        noncurrent_days = noncurrent_version_expiration.value
      }
    }

    # Unfinished multipart uploads are invisible but still billed: clean them up.
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  lifecycle {
    precondition {
      condition     = var.noncurrent_version_expiration_days == null || var.versioning_enabled
      error_message = "noncurrent_version_expiration_days needs versioning_enabled = true."
    }
  }
}

# This resource used to be created conditionally (count), at address this[0].
# Moving it keeps the existing rules on raw and athena-results as they are,
# instead of destroying and recreating them.
moved {
  from = aws_s3_bucket_lifecycle_configuration.this[0]
  to   = aws_s3_bucket_lifecycle_configuration.this
}
