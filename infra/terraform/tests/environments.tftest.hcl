# Tests for the dev and prod settings. Run once per environment file:
#   terraform test -filter=tests/environments.tftest.hcl -var-file=envs/dev.tfvars
#   terraform test -filter=tests/environments.tftest.hcl -var-file=envs/prod.tfvars
# The rules that only apply to prod check var.environment first. As in
# modules.tftest.hcl the provider is mocked, so "apply" creates nothing.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  # Fake ARNs that pass the provider's format checks. Random strings do not.
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-1:123456789012:mock" }
  }
  mock_resource "aws_sqs_queue" {
    defaults = { arn = "arn:aws:sqs:us-east-1:123456789012:mock", id = "https://sqs.us-east-1.amazonaws.com/123456789012/mock" }
  }
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::mock" }
  }
  mock_resource "aws_lambda_function" {
    defaults = { arn = "arn:aws:lambda:us-east-1:123456789012:function:mock" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-1:123456789012:log-group:mock" }
  }
  mock_resource "aws_sfn_state_machine" {
    defaults = { arn = "arn:aws:states:us-east-1:123456789012:stateMachine:mock" }
  }
  mock_resource "aws_glue_job" {
    defaults = { arn = "arn:aws:glue:us-east-1:123456789012:job/mock" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-1:123456789012:key/mock" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-1" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:mock" }
  }
}

run "plan_the_whole_stack" {
  command = apply

  assert {
    condition     = startswith(output.bucket_name, "spendguard-${var.environment}-lake-")
    error_message = "resource names start with spendguard-<env>"
  }
  assert {
    condition     = output.secrets_to_fill == ["spendguard/${var.environment}/source-dsn", "spendguard/${var.environment}/pii-hash-salt"]
    error_message = "both secrets are created, empty, for this environment"
  }
  assert {
    condition     = var.schedule_enabled == false
    error_message = "schedules start off until the secrets have values"
  }
}

run "prod_is_protected_and_fresh" {
  command = apply

  assert {
    condition     = var.environment != "prod" || (!var.force_destroy_bucket && var.secret_recovery_days >= 7 && var.kms_deletion_window_days == 30)
    error_message = "prod must never delete the bucket or secrets by accident"
  }
  assert {
    condition     = var.environment != "prod" || var.schedule_expression == "rate(15 minutes)"
    error_message = "prod runs every 15 minutes to meet the 15 minute freshness requirement"
  }
  assert {
    condition     = var.environment != "prod" || (var.log_retention_days >= 90 && var.raw_retention_days >= 365)
    error_message = "prod keeps logs 90 days and raw files a year"
  }
}

run "rejects_unknown_environment" {
  command = plan
  variables {
    environment = "staging"
  }
  expect_failures = [var.environment]
}
