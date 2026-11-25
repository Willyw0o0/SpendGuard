provider "aws" {
  region = var.aws_region

  # Every resource gets these tags, so cost reports can be split by environment.
  default_tags {
    tags = {
      Project     = "spendguard"
      Environment = var.environment
      ManagedBy   = "terraform"
      Repository  = "spendguard/infra/terraform"
    }
  }
}
