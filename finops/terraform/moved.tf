# Lab 1b moved the buckets into modules/secure-bucket. These blocks tell Terraform
# that each resource has a new address in the code but is the same object in AWS,
# so it updates state instead of destroying and recreating anything.
# Once applied everywhere, they can stay as a record (or be removed later).

# Buckets
moved {
  from = aws_s3_bucket.this["raw"]
  to   = module.bucket["raw"].aws_s3_bucket.this
}

moved {
  from = aws_s3_bucket.this["curated"]
  to   = module.bucket["curated"].aws_s3_bucket.this
}

moved {
  from = aws_s3_bucket.this["athena_results"]
  to   = module.bucket["athena_results"].aws_s3_bucket.this
}

# Public access blocks
moved {
  from = aws_s3_bucket_public_access_block.this["raw"]
  to   = module.bucket["raw"].aws_s3_bucket_public_access_block.this
}

moved {
  from = aws_s3_bucket_public_access_block.this["curated"]
  to   = module.bucket["curated"].aws_s3_bucket_public_access_block.this
}

moved {
  from = aws_s3_bucket_public_access_block.this["athena_results"]
  to   = module.bucket["athena_results"].aws_s3_bucket_public_access_block.this
}

# Encryption
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.this["raw"]
  to   = module.bucket["raw"].aws_s3_bucket_server_side_encryption_configuration.this
}

moved {
  from = aws_s3_bucket_server_side_encryption_configuration.this["curated"]
  to   = module.bucket["curated"].aws_s3_bucket_server_side_encryption_configuration.this
}

moved {
  from = aws_s3_bucket_server_side_encryption_configuration.this["athena_results"]
  to   = module.bucket["athena_results"].aws_s3_bucket_server_side_encryption_configuration.this
}

# Versioning (raw only)
moved {
  from = aws_s3_bucket_versioning.raw
  to   = module.bucket["raw"].aws_s3_bucket_versioning.this[0]
}

# Lifecycle rules (raw and athena-results)
moved {
  from = aws_s3_bucket_lifecycle_configuration.raw
  to   = module.bucket["raw"].aws_s3_bucket_lifecycle_configuration.this[0]
}

moved {
  from = aws_s3_bucket_lifecycle_configuration.athena_results
  to   = module.bucket["athena_results"].aws_s3_bucket_lifecycle_configuration.this[0]
}
