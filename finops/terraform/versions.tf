terraform {
  required_version = ">= 1.10"

  # State and runs in HCP Terraform (Lab 0). Organization comes from TF_CLOUD_ORGANIZATION.
  cloud {
    workspaces {
      name = "northwind-finops"
    }
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region

  # Every resource gets these tags automatically (allocation from day one).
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
