variable "name" {
  description = "Globally unique bucket name."
  type        = string
}

variable "kms_key_arn" {
  description = "ARN of the customer-managed KMS key that encrypts every object. Required: this module never creates an unencrypted bucket."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:kms:", var.kms_key_arn))
    error_message = "kms_key_arn must be the ARN of a KMS key (it starts with arn:aws:kms:)."
  }
}

variable "force_destroy" {
  description = "Allow terraform destroy to delete the bucket even if it still holds objects. Keep false in production."
  type        = bool
  default     = false
  nullable    = false
}

variable "versioning_enabled" {
  description = "Keep previous versions of objects when they are overwritten or deleted."
  type        = bool
  default     = false
  nullable    = false
}

variable "expiration_days" {
  description = "Delete current objects this many days after they are created (null = never)."
  type        = number
  default     = null
}

variable "noncurrent_version_expiration_days" {
  description = "Delete old (noncurrent) versions this many days after they stop being current (null = never). Requires versioning."
  type        = number
  default     = null
}

variable "lifecycle_rule_id" {
  description = "Name of the lifecycle rule, shown in the S3 console."
  type        = string
  default     = "lifecycle"
  nullable    = false
}
