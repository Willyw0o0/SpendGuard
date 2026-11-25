# Every setting that differs between dev and prod is a variable here, with its
# value in envs/dev.tfvars or envs/prod.tfvars.

variable "environment" {
  description = "Deployment environment."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "tables" {
  description = "App database tables to extract. Same list as pipelines/loader."
  type        = list(string)
  default     = ["users", "cards", "merchants", "transactions", "fraud_labels"]
}

variable "lambda_zip_path" {
  description = "Path to the Lambda zip. Empty means build/extract.zip at the repo root (make lambda-zip)."
  type        = string
  default     = ""
}

variable "lambda_memory_mb" {
  type    = number
  default = 512
}

variable "lambda_timeout_seconds" {
  type    = number
  default = 300
  validation {
    condition     = var.lambda_timeout_seconds <= 900
    error_message = "Lambda allows at most 900 seconds."
  }
}

variable "lambda_subnet_ids" {
  description = "Private subnets with a route to RDS. Empty runs the Lambda outside a VPC."
  type        = list(string)
  default     = []
}

variable "lambda_security_group_ids" {
  type    = list(string)
  default = []
}

variable "glue_workers" {
  type    = number
  default = 2
  validation {
    condition     = var.glue_workers >= 2
    error_message = "Glue G.1X jobs need at least 2 workers."
  }
}

variable "schedule_expression" {
  type    = string
  default = "rate(1 hour)"
}

variable "schedule_enabled" {
  description = "Start disabled. Turn on after the secrets have values (see README)."
  type        = bool
  default     = false
}

variable "raw_retention_days" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "secret_recovery_days" {
  type = number
  validation {
    condition     = var.secret_recovery_days == 0 || (var.secret_recovery_days >= 7 && var.secret_recovery_days <= 30)
    error_message = "Secrets Manager allows 0 (delete now) or 7 to 30 days."
  }
}

variable "force_destroy_bucket" {
  description = "Let terraform destroy delete a bucket with files in it. Never in prod."
  type        = bool
  default     = false
}

variable "alert_email" {
  description = "Optional email for failure alerts."
  type        = string
  default     = ""
}

variable "kms_deletion_window_days" {
  description = "Days before a deleted KMS key is destroyed. Data encrypted with it is lost after that."
  type        = number
  default     = 30
  validation {
    condition     = var.kms_deletion_window_days >= 7 && var.kms_deletion_window_days <= 30
    error_message = "KMS allows 7 to 30 days."
  }
}
