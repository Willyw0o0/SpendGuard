variable "name_prefix" {
  description = "Prefix for every resource name, for example spendguard-dev."
  type        = string
}

variable "environment" {
  description = "dev or prod. Used in secret names."
  type        = string
}

variable "bucket_name" {
  type = string
}

variable "bucket_arn" {
  type = string
}

variable "alert_topic_arn" {
  type = string
}

variable "failure_queue_arn" {
  type = string
}

variable "tables" {
  description = "Tables the state machine extracts, in the order the Map state starts them."
  type        = list(string)
}

variable "lambda_zip_path" {
  description = "Deployment zip built by scripts/build_lambda.sh."
  type        = string
}

variable "lambda_memory_mb" {
  type = number
}

variable "lambda_timeout_seconds" {
  type = number
}

variable "lambda_subnet_ids" {
  description = "Private subnets that can reach the RDS app database. Empty runs the Lambda outside a VPC."
  type        = list(string)
  default     = []
}

variable "lambda_security_group_ids" {
  type    = list(string)
  default = []
}

variable "glue_script_path" {
  type = string
}

variable "glue_workers" {
  description = "Number of G.1X Glue workers (2 is the minimum)."
  type        = number
}

variable "state_machine_template_path" {
  type = string
}

variable "schedule_expression" {
  description = "EventBridge Scheduler expression, for example rate(15 minutes)."
  type        = string
}

variable "schedule_enabled" {
  type = bool
}

variable "log_retention_days" {
  type = number
}

variable "secret_recovery_days" {
  description = "Days a deleted secret can be restored. 0 deletes at once (dev only)."
  type        = number
}

variable "kms_key_arn" {
  description = "Customer managed key from the kms module."
  type        = string
}
