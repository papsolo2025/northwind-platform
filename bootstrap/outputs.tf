output "hcp_role_arn" {
  value = aws_iam_role.hcp.arn
}

output "github_finops_role_arn" {
  description = "Put this in the repo secret AWS_FINOPS_ROLE_ARN."
  value       = aws_iam_role.github_finops.arn
}

output "github_routines_role_arn" {
  description = "Put this in the repo secret AWS_ROUTINES_ROLE_ARN (Lab 11 part 2)."
  value       = aws_iam_role.github_routines.arn
}

output "guardrail_policy_arn" {
  value = aws_iam_policy.guardrail.arn
}
