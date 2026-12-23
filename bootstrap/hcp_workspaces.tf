# The HCP Terraform workspaces, each with dynamic AWS credentials turned on.
locals {
  workspaces = {
    "northwind-finops"   = { dir = "finops/terraform", auto_apply = false }
    "northwind-controls" = { dir = "finops/controls/terraform", auto_apply = false }
    "northwind-eks"      = { dir = "platform/eks", auto_apply = false }
  }
}

resource "tfe_project" "northwind" {
  name = "northwind-platform"
}

resource "tfe_workspace" "this" {
  for_each          = local.workspaces
  name              = each.key
  project_id        = tfe_project.northwind.id
  working_directory = each.value.dir
  auto_apply        = each.value.auto_apply
  # Connect each workspace to the GitHub repo in the HCP UI (Settings > Version Control),
  # so pull requests get a speculative plan and merges to main queue an apply.
  tag_names = ["northwind"]
}

resource "tfe_variable" "aws_auth" {
  for_each     = tfe_workspace.this
  workspace_id = each.value.id
  category     = "env"
  key          = "TFC_AWS_PROVIDER_AUTH"
  value        = "true"
}

resource "tfe_variable" "aws_role" {
  for_each     = tfe_workspace.this
  workspace_id = each.value.id
  category     = "env"
  key          = "TFC_AWS_RUN_ROLE_ARN"
  value        = aws_iam_role.hcp.arn
}

resource "tfe_variable" "alert_email" {
  workspace_id = tfe_workspace.this["northwind-controls"].id
  category     = "terraform"
  key          = "alert_email"
  value        = var.alert_email
}

resource "tfe_variable" "budget_email" {
  workspace_id = tfe_workspace.this["northwind-finops"].id
  category     = "terraform"
  key          = "budget_email"
  value        = var.alert_email
}

resource "tfe_variable" "controls_repo" {
  workspace_id = tfe_workspace.this["northwind-controls"].id
  category     = "terraform"
  key          = "github_repo"
  value        = var.github_repo
}
