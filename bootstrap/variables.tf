variable "region" {
  type    = string
  default = "us-west-2"
}

variable "owner" {
  type    = string
  default = "solomon-atta"
}

variable "team" {
  description = "Team that owns this cost (team tag). Must match a team in the cost reports."
  type        = string
  default     = "platform"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}$", var.team))
    error_message = "team must be lower case letters, numbers and hyphens, for example platform."
  }
}

variable "cost_center" {
  description = "Cost centre the spend is charged to (cost_center tag), in the form CC-1234."
  type        = string
  default     = "CC-1010"

  validation {
    condition     = can(regex("^CC-[0-9]{4}$", var.cost_center))
    error_message = "cost_center must look like CC-1234."
  }
}

variable "hcp_organization" {
  description = "Your HCP Terraform organization name."
  type        = string
}

variable "github_repo" {
  description = "owner/repo, for example solomonatta/northwind-platform."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repo))
    error_message = "github_repo must look like owner/repo."
  }
}

variable "allowed_instance_types" {
  description = "The only EC2 instance types the deploy roles may launch."
  type        = list(string)
  default     = ["t3.micro", "t3.small", "t3.medium", "t4g.small", "t4g.medium", "m7g.large"]
}

variable "alert_email" {
  description = "Where cost alerts go. Stored in the northwind-controls workspace."
  type        = string
}
