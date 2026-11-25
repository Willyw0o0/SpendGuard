terraform {
  # 1.11+ for terraform test mocks during plan. Pinned exactly in CI.
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.70"
    }
  }

  # Remote state in S3 (bucket from bootstrap/). Values come from
  # envs/<env>.backend.hcl plus -backend-config="bucket=...".
  # use_lockfile locks with an S3 object, so no DynamoDB table is needed.
  backend "s3" {}
}
