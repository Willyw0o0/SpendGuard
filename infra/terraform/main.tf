# SpendGuard on AWS: the serverless ingest (pipelines/aws) and what it needs.
#
#   kms        one customer managed key that encrypts everything below
#   data_lake  S3 bucket: raw/, curated/, state/, scripts/
#   alerts     SNS topic and SQS failure queue
#   ingest     Lambda extract, Glue dedupe, Step Functions, schedule, IAM, alarms
#
# Plan with: terraform plan -var-file=envs/dev.tfvars   (see README.md)

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "spendguard-${var.environment}"
  repo_root   = "${path.root}/../.."
  lambda_zip  = var.lambda_zip_path != "" ? var.lambda_zip_path : "${local.repo_root}/build/extract.zip"
}

module "kms" {
  source               = "./modules/kms"
  name_prefix          = local.name_prefix
  deletion_window_days = var.kms_deletion_window_days
}

module "data_lake" {
  source             = "./modules/data_lake"
  name_prefix        = local.name_prefix
  account_id         = data.aws_caller_identity.current.account_id
  raw_retention_days = var.raw_retention_days
  force_destroy      = var.force_destroy_bucket
  kms_key_arn        = module.kms.key_arn
}

module "alerts" {
  source      = "./modules/alerts"
  name_prefix = local.name_prefix
  alert_email = var.alert_email
  kms_key_arn = module.kms.key_arn
}

module "ingest" {
  source            = "./modules/ingest"
  name_prefix       = local.name_prefix
  environment       = var.environment
  bucket_name       = module.data_lake.bucket_name
  bucket_arn        = module.data_lake.bucket_arn
  alert_topic_arn   = module.alerts.topic_arn
  failure_queue_arn = module.alerts.queue_arn
  kms_key_arn       = module.kms.key_arn
  tables            = var.tables

  lambda_zip_path           = local.lambda_zip
  lambda_memory_mb          = var.lambda_memory_mb
  lambda_timeout_seconds    = var.lambda_timeout_seconds
  lambda_subnet_ids         = var.lambda_subnet_ids
  lambda_security_group_ids = var.lambda_security_group_ids

  glue_script_path            = "${local.repo_root}/pipelines/aws/glue/dedupe_raw_job.py"
  glue_workers                = var.glue_workers
  state_machine_template_path = "${local.repo_root}/pipelines/aws/step_functions/ingest.asl.json"

  schedule_expression  = var.schedule_expression
  schedule_enabled     = var.schedule_enabled
  log_retention_days   = var.log_retention_days
  secret_recovery_days = var.secret_recovery_days
}
