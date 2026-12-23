# Trust between HCP Terraform and AWS: no stored keys.
data "tls_certificate" "hcp" {
  url = "https://app.terraform.io"
}

resource "aws_iam_openid_connect_provider" "hcp" {
  url             = "https://app.terraform.io"
  client_id_list  = ["aws.workload.identity"]
  thumbprint_list = [data.tls_certificate.hcp.certificates[0].sha1_fingerprint]
}

data "aws_iam_policy_document" "hcp_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.hcp.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "app.terraform.io:aud"
      values   = ["aws.workload.identity"]
    }
    # Only runs from this organization's northwind-* workspaces may assume the role.
    condition {
      test     = "StringLike"
      variable = "app.terraform.io:sub"
      values   = ["organization:${var.hcp_organization}:project:*:workspace:northwind-*:run_phase:*"]
    }
  }
}

resource "aws_iam_role" "hcp" {
  name                 = "northwind-hcp-terraform"
  assume_role_policy   = data.aws_iam_policy_document.hcp_trust.json
  max_session_duration = 3600
}

# Broad permissions for a learning account, always fenced by the guardrail's explicit denies.
resource "aws_iam_role_policy_attachment" "hcp_admin" {
  role       = aws_iam_role.hcp.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

resource "aws_iam_role_policy_attachment" "hcp_guardrail" {
  role       = aws_iam_role.hcp.name
  policy_arn = aws_iam_policy.guardrail.arn
}
