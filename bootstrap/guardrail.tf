# The single-account equivalent of an SCP: explicit denies attached to every automation role.
# An explicit deny always wins over any allow, so even AdministratorAccess cannot get around it.

# The approved instance types come from policy/guardrails.yaml, the same file the
# pull request policy reads, so the check before merge and the deny in AWS can't disagree.
locals {
  guardrails = yamldecode(file("${path.module}/../policy/guardrails.yaml")).guardrails
}

data "aws_iam_policy_document" "guardrail" {
  statement {
    sid       = "DenyUnapprovedInstanceTypes"
    effect    = "Deny"
    actions   = ["ec2:RunInstances"]
    resources = ["arn:aws:ec2:*:*:instance/*"]
    condition {
      test     = "StringNotEquals"
      variable = "ec2:InstanceType"
      values   = local.guardrails.approved_instance_types
    }
  }

  statement {
    sid    = "DenyOtherRegions"
    effect = "Deny"
    not_actions = [
      "iam:*", "sts:*", "organizations:*", "budgets:*", "ce:*", "cur:*", "bcm-data-exports:*",
      "support:*", "cloudfront:*", "route53:*", "s3:GetBucketLocation", "s3:ListAllMyBuckets",
      "cloudwatch:*", "sns:*", "health:*", "pricing:*",
    ]
    resources = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region, "us-east-1"] # us-east-1 hosts billing metrics and global endpoints
    }
  }

  statement {
    sid    = "DenyTurningOffCostControls"
    effect = "Deny"
    actions = [
      "budgets:DeleteBudgetAction",
      "ce:DeleteAnomalyMonitor",
      "ce:DeleteAnomalySubscription",
    ]
    resources = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "aws:PrincipalTag/may-change-cost-controls"
      values   = ["true"]
    }
  }

  statement {
    sid       = "DenyExpensiveServices"
    effect    = "Deny"
    actions   = ["redshift:CreateCluster", "sagemaker:CreateEndpoint", "ec2:PurchaseReservedInstancesOffering", "savingsplans:CreateSavingsPlan"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "guardrail" {
  name        = "northwind-guardrail"
  description = "Denies unapproved instance types, other regions, disabling cost controls and expensive services."
  policy      = data.aws_iam_policy_document.guardrail.json
}
