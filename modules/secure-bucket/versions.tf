terraform {
  # nullable (1.1+) and precondition (1.2+) are used; 1.5 is a sensible floor.
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # Separate bucket-setting resources and bucket_key_enabled need provider 5.x.
      version = ">= 5.0"
    }
  }
}
