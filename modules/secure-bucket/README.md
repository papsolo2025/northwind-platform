# secure-bucket

This Terraform module creates a private, encrypted S3 bucket, with protections you can't switch off.

## Why I built it

S3 is where this platform keeps its files, like the monthly cloud bills, and each storage location in S3 is called a bucket. Set one up badly and you can leak data to the internet or leave it unencrypted.

So every bucket here goes through this one module. Each one comes out private, encrypted with a key I manage, and configured the same way. You get to choose a few things, like whether to keep old versions of files, but you can't turn the protections off.

## What it always does

1. Blocks all public access. All four of S3's public access block settings are on, so the bucket can't be made public through a bucket policy, a public ACL or a mistake.
2. Encrypts every object with a customer-managed KMS key. You have to pass the key's ARN, and the module rejects anything that isn't one, so it can't create an unencrypted bucket.
3. Turns on S3 Bucket Keys. S3 uses a short-lived bucket-level key instead of calling KMS for every object, which AWS says cuts KMS request costs by up to 99%.
4. Cleans up failed uploads. Incomplete multipart uploads are removed after a day, so half-finished uploads don't sit there costing money.

## Inputs

1. `name` (string, required): the bucket name. S3 bucket names are global across all AWS accounts, so it has to be unique worldwide. Northwind adds the account ID as a prefix.
2. `kms_key_arn` (string, required): the ARN of the customer-managed KMS key. It must start with `arn:aws:kms:`, otherwise the plan fails with a clear message.
3. `force_destroy` (bool, default `false`): if `true`, `terraform destroy` will delete the bucket even when it still holds files, which deletes the data too, including old versions. Leave it `false` for anything real.
4. `versioning_enabled` (bool, default `false`): keeps previous versions of files when they're overwritten or deleted, so mistakes can be undone.
5. `expiration_days` (number, default `null`, meaning never): deletes current files this many days after they're created. Useful for scratch data such as query results.
6. `noncurrent_version_expiration_days` (number, default `null`, meaning never): deletes old versions this many days after they've been replaced. It needs `versioning_enabled = true`, and the module won't accept it otherwise.
7. `lifecycle_rule_id` (string, default `"lifecycle"`): the name of the clean-up rule as it appears in the S3 console.

## Outputs

1. `id`: the bucket ID, which is the same as its name.
2. `arn`: the bucket ARN, for use in IAM policies.
3. `bucket`: the bucket name.

## Example

```hcl
module "raw_bucket" {
  source = "../../modules/secure-bucket"

  name        = "finops-dp-<account-id>-raw"
  kms_key_arn = aws_kms_key.finops_data.arn

  # Keep old versions for 30 days, so an accidental delete can be undone.
  versioning_enabled                 = true
  noncurrent_version_expiration_days = 30
  lifecycle_rule_id                  = "expire-old-versions"
}
```

## Built-in checks

1. `kms_key_arn` has to look like a KMS key ARN. A wrong value fails at plan time, before anything is created.
2. `force_destroy`, `versioning_enabled` and `lifecycle_rule_id` don't accept `null`, so they always have a real value.
3. Expiring old versions without versioning turned on would quietly do nothing, so the module stops the plan instead.

## Limits and decisions

1. There's no bucket policy yet. I plan to add one that denies any request not using HTTPS and any upload not using the approved KMS key.
2. In the Northwind environment, which is non-production, I've set `force_destroy` to `true` on all three buckets so I can tear everything down cleanly. In production it should stay `false`, at least on the raw bucket that holds the original data. Versioning protects you from overwrites and deletes, but not from a destroy.
3. The module needs Terraform 1.5 or later and AWS provider 5.0 or later, set as minimums in `versions.tf`. The configuration that uses it pins exact versions through its lock file.
