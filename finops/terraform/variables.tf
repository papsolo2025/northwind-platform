variable "region" {
  description = "AWS region for the project."
  type        = string
  default     = "us-west-2"
}

variable "owner" {
  description = "Owner tag value (your name)."
  type        = string
  default     = "solomon-atta"
}

variable "budget_email" {
  description = "Email address that receives the budget alerts."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.budget_email))
    error_message = "budget_email must be a valid email address."
  }
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget for this learning project, in USD."
  type        = number
  default     = 10

  # Guardrail: a learning project should never need a big budget.
  validation {
    condition     = var.monthly_budget_usd > 0 && var.monthly_budget_usd <= 50
    error_message = "monthly_budget_usd must be between 1 and 50 for this project."
  }
}

variable "athena_scan_limit_mb" {
  description = "Maximum data one Athena query may scan, in MB (cost guardrail)."
  type        = number
  default     = 1024

  validation {
    condition     = var.athena_scan_limit_mb >= 10
    error_message = "Athena requires a per-query scan limit of at least 10 MB."
  }
}
