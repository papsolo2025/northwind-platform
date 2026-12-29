# Policy as code

Read this before you write Terraform for Northwind. Every pull request is checked against these rules, so knowing them first saves you a failed check.

## Where the approved values live

[`guardrails.yaml`](guardrails.yaml) is the one place for the approved values: the required tags, the allowed environments and the approved instance types. Two layers read it, so they always agree:

| Layer | When it runs | What happens |
| --- | --- | --- |
| [`terraform.rego`](terraform.rego), run by Conftest | On every pull request, before merge | The `policy (conftest)` check fails and says what to fix |
| [`bootstrap/guardrail.tf`](../bootstrap/guardrail.tf), an IAM explicit deny | In AWS, at run time | The API call is denied, even for admins |

To change an approved value, edit `guardrails.yaml` in a pull request. Code owners review it, and both layers follow when it merges (the IAM guardrail on the next bootstrap apply).

## The rules

| Rule | Why | How to fix a failure |
| --- | --- | --- |
| The `aws` provider has `default_tags` with all six tags: project, environment, owner, team, cost_center, managed_by | Every cost needs an owner and a budget | Add the missing tags to `default_tags` in the provider block. Values can come from variables |
| The `environment` tag is `dev`, `staging` or `prod` | Reports group costs the same way | Use one of the allowed values |
| S3 buckets are declared only in `modules/secure-bucket` | The module blocks public access and encrypts with KMS, so no bucket is weaker | Use `module "…" { source = "…/modules/secure-bucket" }` instead of `aws_s3_bucket` |
| Public access blocks set all four flags to `true` | A bucket must never be public | Set `block_public_acls`, `block_public_policy`, `ignore_public_acls` and `restrict_public_buckets` to `true` |
| Bucket encryption uses `aws:kms` | A customer-managed key controls who can decrypt, and every use is logged | Set `sse_algorithm = "aws:kms"` with a KMS key |
| KMS keys have `enable_key_rotation = true` | New key material every year, automatically | Add `enable_key_rotation = true` |
| Every Athena workgroup sets `bytes_scanned_cutoff_per_query` | Athena bills by data scanned; one bad query shouldn't run up the bill | Add a per-query scan limit to the workgroup's `configuration` |
| `aws_instance` and `aws_launch_template` use an approved instance type | Small, current-generation, cost-controlled instances only | Pick a type from `guardrails.yaml`, or propose adding one there |

A value Terraform works out later, such as `"${var.environment}"`, can't be checked before the plan; the rules check literal values. Variable validation checks the inputs at plan time.

## Run the checks yourself

Conftest is installed in the dev container. From the repository root:

```bash
# The same check CI runs on every pull request
conftest test --parser hcl2 --combine --policy policy --data policy/guardrails.yaml $(git ls-files '*.tf')

# The policy's own unit tests: a passing and a failing case for each rule
conftest verify --policy policy --data policy/guardrails.yaml
```

If `guardrails.yaml` isn't loaded, every check fails with a message saying so, rather than passing by mistake.
