# Lab 11 part 2: a role for the scheduled FinOps routines, and nothing else.
#
# The routines only read: they run Athena queries over the curated bill, read the control
# totals and, in part 3, read this account's budgets. So this role is narrower than
# northwind-github-finops: no ReadOnlyAccess, no writes outside the Athena results folder,
# and KMS use only through the FinOps data key.
# It trusts the same GitHub OIDC provider, and only workflows on main in this repo.
#
# Bucket names follow the data platform's pattern (finops-dp-<account>-<name>), so this file
# needs no outputs from finops/terraform and contains no account ID.

data "aws_caller_identity" "current" {}

locals {
  account     = data.aws_caller_identity.current.account_id
  data_prefix = "finops-dp-${local.account}"
}

resource "aws_iam_role" "github_routines" {
  name                 = "northwind-github-routines"
  description          = "Scheduled FinOps routines (Lab 11): read-only Athena over the curated bill"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "github_routines" {
  statement {
    sid = "RunQueriesInTheFinopsWorkgroup"
    actions = [
      "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
      "athena:StopQueryExecution", "athena:GetWorkGroup",
    ]
    resources = ["arn:aws:athena:${var.region}:${local.account}:workgroup/finops"]
  }

  statement {
    sid     = "ReadTheCatalog"
    actions = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
    resources = [
      "arn:aws:glue:${var.region}:${local.account}:catalog",
      "arn:aws:glue:${var.region}:${local.account}:database/finops",
      "arn:aws:glue:${var.region}:${local.account}:table/finops/*",
    ]
  }

  # The bill (curated), the lookups and the control totals (raw): read only.
  statement {
    sid     = "ListTheDataBuckets"
    actions = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [
      "arn:aws:s3:::${local.data_prefix}-raw",
      "arn:aws:s3:::${local.data_prefix}-curated",
    ]
  }

  statement {
    sid     = "ReadTheData"
    actions = ["s3:GetObject"]
    resources = [
      "arn:aws:s3:::${local.data_prefix}-curated/*",
      "arn:aws:s3:::${local.data_prefix}-raw/northwind/*",
      "arn:aws:s3:::${local.data_prefix}-raw/lookups/*",
      "arn:aws:s3:::${local.data_prefix}-raw/control/*",
    ]
  }

  # Athena writes each query's result as the caller, into the workgroup's results folder.
  statement {
    sid       = "ListTheResultsBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
    resources = ["arn:aws:s3:::${local.data_prefix}-athena-results"]
  }

  statement {
    sid       = "WriteQueryResults"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
    resources = ["arn:aws:s3:::${local.data_prefix}-athena-results/results/*"]
  }

  # Part 3: the daily routine reads this account's own budgets. Read only.
  statement {
    sid       = "ViewTheBudgets"
    actions   = ["budgets:ViewBudget"]
    resources = ["arn:aws:budgets::${local.account}:budget/*"]
  }

  # Everything is encrypted with the FinOps data key. Use it only through S3, and only that key.
  statement {
    sid       = "UseTheFinopsDataKey"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = ["arn:aws:kms:${var.region}:${local.account}:key/*"]
    condition {
      test     = "ForAnyValue:StringEquals"
      variable = "kms:ResourceAliases"
      values   = ["alias/finops-data"]
    }
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["s3.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "github_routines" {
  name   = "finops-routines-read"
  role   = aws_iam_role.github_routines.id
  policy = data.aws_iam_policy_document.github_routines.json
}

resource "aws_iam_role_policy_attachment" "github_routines_guardrail" {
  role       = aws_iam_role.github_routines.name
  policy_arn = aws_iam_policy.guardrail.arn
}
