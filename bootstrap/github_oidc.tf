# Trust between GitHub Actions and AWS, for the scheduled FinOps pipelines.
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  # AWS validates GitHub's certificate itself; the thumbprint is required by the API but not used.
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

locals {
  github_owner = split("/", var.github_repo)[0]
  github_name  = split("/", var.github_repo)[1]
  github_main_subjects = [
    "repo:${local.github_owner}@${var.github_owner_id}/${local.github_name}@${var.github_repo_id}:ref:refs/heads/main",
    "repo:${var.github_repo}:ref:refs/heads/main",
  ]
}

data "aws_iam_policy_document" "github_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Only workflows on main in this repo. GitHub's subject now carries the owner's and the
    # repository's numeric IDs (repo:OWNER@ID/REPO@ID:ref:...), which can't be reused if the
    # repo is deleted and recreated under the same name. We accept that form, pinned to our IDs,
    # and the plain form for tokens that still use it. Both mean main of this repository only.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.github_main_subjects
    }
  }
}

resource "aws_iam_role" "github_finops" {
  name               = "northwind-github-finops"
  assume_role_policy = data.aws_iam_policy_document.github_trust.json
}

# Read everything (Custodian scans, Cost Explorer) ...
resource "aws_iam_role_policy_attachment" "github_readonly" {
  role       = aws_iam_role.github_finops.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# ... plus the few writes the pipelines need.
data "aws_iam_policy_document" "github_finops" {
  statement {
    sid       = "RunAthenaQueries"
    actions   = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution"]
    resources = ["arn:aws:athena:${var.region}:*:workgroup/finops"]
  }
  statement {
    sid       = "WriteQueryResultsAndReports"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = ["arn:aws:s3:::finops-dp-*", "arn:aws:s3:::finops-dp-*/*"]
  }
  statement {
    sid       = "ReadGlue"
    actions   = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartitions"]
    resources = ["*"]
  }
  statement {
    sid       = "CostExplorer"
    actions   = ["ce:Get*", "ce:Describe*", "ce:List*"]
    resources = ["*"]
  }
  statement {
    sid       = "PublishAlerts"
    actions   = ["sns:Publish"]
    resources = ["arn:aws:sns:${var.region}:*:finops-alerts"]
  }
  statement {
    sid = "CustodianDevFixes"
    actions = [
      "logs:PutRetentionPolicy", "s3:PutLifecycleConfiguration", "ecr:PutLifecyclePolicy",
      "ec2:CreateTags", "ec2:StopInstances", "ec2:ReleaseAddress",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/environment"
      values   = ["dev"]
    }
  }
}

resource "aws_iam_role_policy" "github_finops" {
  name   = "finops-pipeline-writes"
  role   = aws_iam_role.github_finops.id
  policy = data.aws_iam_policy_document.github_finops.json
}

resource "aws_iam_role_policy_attachment" "github_guardrail" {
  role       = aws_iam_role.github_finops.name
  policy_arn = aws_iam_policy.guardrail.arn
}
