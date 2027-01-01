# bootstrap: run once, by hand, from the codespace

Creates the trust that lets everything else run without stored keys:

1. **HCP Terraform -> AWS (OIDC):** an IAM role that HCP Terraform runs assume for each plan and apply.
2. **GitHub Actions -> AWS (OIDC):** a read-mostly role for the scheduled FinOps pipelines (reports, Custodian),
   and `northwind-github-routines`, a narrower read-only role for the Lab 11 routines (Athena queries over
   the curated bill; output `github_routines_role_arn`, saved as the secret `AWS_ROUTINES_ROLE_ARN`).
3. **Guardrail policy:** attached to both roles. Blocks unapproved instance types and regions:
   the single-account equivalent of an SCP.
4. **HCP Terraform workspaces:** northwind-finops, northwind-controls and northwind-eks, with the
   environment variables that turn on dynamic AWS credentials.

```bash
aws sso login                     # your own identity, once
terraform login                   # HCP Terraform token
export TF_CLOUD_ORGANIZATION=<your HCP org>
cd bootstrap
cp terraform.tfvars.example terraform.tfvars   # edit; github_owner_id and github_repo_id: gh api repos/OWNER/REPO --jq '.owner.id, .id'
terraform init && terraform apply
```

This workspace uses **local execution** (it runs in your codespace with your SSO credentials) but
keeps its state in HCP Terraform. Every other workspace runs remotely with dynamic credentials.
