# One time setup, run by a person with admin rights, before the first deploy:
#   1. an S3 bucket for Terraform state (versioned, encrypted, private)
#   2. GitHub's OIDC identity provider, so Actions can get short lived AWS
#      credentials without storing access keys anywhere
#   3. one deploy role per environment, which only the matching GitHub
#      environment (dev or prod) of this repository can assume
#
# This uses local state on purpose (it creates the remote state bucket).
# Keep its terraform.tfstate somewhere safe; it holds no secrets.

terraform {
  required_version = ">= 1.11.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.70"
    }
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = { Project = "spendguard", ManagedBy = "terraform-bootstrap" }
  }
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "github_repository" {
  description = "owner/name of the GitHub repository that deploys, for example william/spendguard."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "Use the form owner/name."
  }
}

variable "environments" {
  type    = list(string)
  default = ["dev", "prod"]
}

data "aws_caller_identity" "current" {}

locals {
  account_id   = data.aws_caller_identity.current.account_id
  state_bucket = "spendguard-tfstate-${local.account_id}"
}

# ---------- state bucket ----------

resource "aws_s3_bucket" "state" {
  # checkov:skip=CKV_AWS_18:A state bucket for one person does not need its own access log bucket.
  # checkov:skip=CKV_AWS_144:Versioning protects state. Cross region replication is not worth the cost here.
  # checkov:skip=CKV2_AWS_62:Nothing consumes events from the state bucket.
  bucket = local.state_bucket
  lifecycle {
    prevent_destroy = true # losing state means Terraform forgets what it built
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled" # every state change can be rolled back
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "aws:kms" # the AWS managed S3 key, so no key to create first
    }
    bucket_key_enabled = true
  }
}

# Keep old state versions 90 days for rollback, then delete them.
resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    id     = "expire-old-state"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
  depends_on = [aws_s3_bucket_versioning.state]
}

# ---------- GitHub OIDC ----------

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# ---------- deploy roles ----------

resource "aws_iam_role" "deploy" {
  for_each = toset(var.environments)
  name     = "spendguard-deploy-${each.key}"

  # Only a workflow job that runs in this repository's "<env>" GitHub
  # environment gets a token with this subject. Required reviewers on the prod
  # environment therefore also guard the prod role.
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.github_repository}:environment:${each.key}"
        }
      }
    }]
  })
}

# What a deploy may change: only resources named spendguard-<env>-* (and the
# spendguard/<env>/ secrets), plus its own state file.
resource "aws_iam_role_policy" "deploy" {
  for_each = toset(var.environments)
  name     = "deploy-${each.key}"
  role     = aws_iam_role.deploy[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "StateFile"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.state.arn}/spendguard/${each.key}/*"
      },
      {
        Sid      = "StateBucketList"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.state.arn
      },
      {
        Sid    = "OwnResources"
        Effect = "Allow"
        Action = [
          "s3:*", "lambda:*", "states:*", "glue:*", "sns:*", "sqs:*", "scheduler:*",
          "secretsmanager:CreateSecret", "secretsmanager:DeleteSecret", "secretsmanager:DescribeSecret",
          "secretsmanager:TagResource", "secretsmanager:UpdateSecret", "secretsmanager:GetResourcePolicy",
          "logs:*", "cloudwatch:PutMetricAlarm", "cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms",
          "cloudwatch:ListTagsForResource", "cloudwatch:TagResource",
        ]
        Resource = [
          "arn:aws:s3:::spendguard-${each.key}-*",
          "arn:aws:lambda:${var.aws_region}:${local.account_id}:function:spendguard-${each.key}-*",
          "arn:aws:states:${var.aws_region}:${local.account_id}:stateMachine:spendguard-${each.key}-*",
          "arn:aws:glue:${var.aws_region}:${local.account_id}:job/spendguard-${each.key}-*",
          "arn:aws:glue:${var.aws_region}:${local.account_id}:securityConfiguration/spendguard-${each.key}-*",
          "arn:aws:sns:${var.aws_region}:${local.account_id}:spendguard-${each.key}-*",
          "arn:aws:sqs:${var.aws_region}:${local.account_id}:spendguard-${each.key}-*",
          "arn:aws:scheduler:${var.aws_region}:${local.account_id}:schedule/default/spendguard-${each.key}-*",
          "arn:aws:secretsmanager:${var.aws_region}:${local.account_id}:secret:spendguard/${each.key}/*",
          "arn:aws:logs:${var.aws_region}:${local.account_id}:log-group:*spendguard-${each.key}-*",
          "arn:aws:cloudwatch:${var.aws_region}:${local.account_id}:alarm:spendguard-${each.key}-*",
        ]
      },
      {
        # Roles for the services, only with our prefix, and PassRole only to them.
        Sid    = "ServiceRoles"
        Effect = "Allow"
        Action = [
          "iam:CreateRole", "iam:DeleteRole", "iam:GetRole", "iam:TagRole", "iam:UpdateAssumeRolePolicy",
          "iam:PutRolePolicy", "iam:GetRolePolicy", "iam:DeleteRolePolicy", "iam:ListRolePolicies",
          "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:ListAttachedRolePolicies",
          "iam:ListInstanceProfilesForRole", "iam:PassRole",
        ]
        Resource = "arn:aws:iam::${local.account_id}:role/spendguard-${each.key}-*"
      },
      {
        # The environment's KMS key. Keys have random ids, so the policy
        # matches on the Environment tag that default_tags adds.
        Sid      = "OwnKey"
        Effect   = "Allow"
        Action   = ["kms:*"]
        Resource = "arn:aws:kms:${var.aws_region}:${local.account_id}:key/*"
        Condition = {
          StringEquals = { "aws:ResourceTag/Environment" = each.key }
        }
      },
      {
        Sid      = "OwnKeyAlias"
        Effect   = "Allow"
        Action   = ["kms:CreateAlias", "kms:DeleteAlias", "kms:UpdateAlias"]
        Resource = "arn:aws:kms:${var.aws_region}:${local.account_id}:alias/spendguard-${each.key}"
      },
      {
        # CreateKey has no resource to scope, so require the Environment tag on the new key.
        Sid       = "CreateTaggedKey"
        Effect    = "Allow"
        Action    = ["kms:CreateKey", "kms:TagResource"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestTag/Environment" = each.key } }
      },
      {
        # Read only calls that do not support resource level permissions.
        Sid    = "Describe"
        Effect = "Allow"
        Action = [
          "sts:GetCallerIdentity", "logs:DescribeLogGroups", "glue:GetSecurityConfigurations",
          "ec2:DescribeSubnets", "ec2:DescribeSecurityGroups", "ec2:DescribeVpcs",
          "ec2:DescribeNetworkInterfaces", "xray:GetSamplingRules", "kms:ListAliases",
        ]
        Resource = "*"
      },
    ]
  })
}

output "state_bucket" {
  description = "Set as the TF_STATE_BUCKET repository variable in GitHub."
  value       = aws_s3_bucket.state.bucket
}

output "deploy_role_arns" {
  description = "Set each as AWS_DEPLOY_ROLE_ARN in the matching GitHub environment."
  value       = { for env, role in aws_iam_role.deploy : env => role.arn }
}
