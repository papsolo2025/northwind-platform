terraform {
  required_version = ">= 1.10"

  # State in HCP Terraform. Organization comes from the TF_CLOUD_ORGANIZATION environment variable.
  cloud {
    workspaces {
      name = "northwind-bootstrap"
    }
  }

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
    tfe = { source = "hashicorp/tfe", version = "~> 0.60" }
    tls = { source = "hashicorp/tls", version = "~> 4.0" }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      project     = "northwind-platform"
      environment = "dev"
      owner       = var.owner
      team        = var.team
      cost_center = var.cost_center
      managed_by  = "terraform"
    }
  }
}

provider "tfe" {
  organization = var.hcp_organization
}
