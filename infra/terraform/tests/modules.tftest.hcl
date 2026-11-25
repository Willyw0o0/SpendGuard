# Unit tests for the child modules. No AWS account and nothing is created:
# the AWS provider is mocked, so "apply" here only fills computed values (ids,
# ARNs) with fake ones. That lets the assertions read rendered policies.
# Run from infra/terraform: terraform test -filter=tests/modules.tftest.hcl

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

variables {
  name_prefix = "spendguard-test"
  environment = "dev"

  # data_lake inputs
  account_id         = "123456789012"
  raw_retention_days = 30

  # ingest inputs
  bucket_name                 = "spendguard-test-lake-123456789012"
  bucket_arn                  = "arn:aws:s3:::spendguard-test-lake-123456789012"
  alert_topic_arn             = "arn:aws:sns:us-east-1:123456789012:spendguard-test-alerts"
  failure_queue_arn           = "arn:aws:sqs:us-east-1:123456789012:spendguard-test-failures"
  tables                      = ["users", "transactions"]
  lambda_zip_path             = "does-not-exist.zip"
  lambda_memory_mb            = 512
  lambda_timeout_seconds      = 300
  glue_script_path            = "../../pipelines/aws/glue/dedupe_raw_job.py"
  glue_workers                = 2
  state_machine_template_path = "../../pipelines/aws/step_functions/ingest.asl.json"
  schedule_expression         = "rate(1 hour)"
  schedule_enabled            = false
  log_retention_days          = 14
  secret_recovery_days        = 0

  # shared
  kms_key_arn          = "arn:aws:kms:us-east-1:123456789012:key/11111111-2222-3333-4444-555555555555"
  deletion_window_days = 7
}

# ---------- data lake ----------

run "lake_is_private_encrypted_and_versioned" {
  command = apply
  module {
    source = "./modules/data_lake"
  }

  assert {
    condition     = aws_s3_bucket.lake.bucket == "spendguard-test-lake-123456789012"
    error_message = "bucket name must be <prefix>-lake-<account id>"
  }
  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.lake.block_public_acls,
      aws_s3_bucket_public_access_block.lake.block_public_policy,
      aws_s3_bucket_public_access_block.lake.ignore_public_acls,
      aws_s3_bucket_public_access_block.lake.restrict_public_buckets,
    ])
    error_message = "every public access block setting must be on"
  }
  assert {
    condition     = aws_s3_bucket_versioning.lake.versioning_configuration[0].status == "Enabled"
    error_message = "versioning must be on so watermarks can be rolled back"
  }
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.lake.rule).apply_server_side_encryption_by_default).kms_master_key_id == var.kms_key_arn
    error_message = "objects must be encrypted with the environment's KMS key"
  }
  assert {
    condition     = [for r in aws_s3_bucket_lifecycle_configuration.lake.rule : r.expiration[0].days if r.id == "expire-raw"][0] == 30
    error_message = "raw/ must expire after raw_retention_days"
  }
  assert {
    condition     = jsondecode(aws_s3_bucket_policy.lake.policy).Statement[0].Condition.Bool["aws:SecureTransport"] == "false"
    error_message = "the bucket policy must deny plain HTTP"
  }
  assert {
    condition     = aws_s3_bucket.lake.force_destroy == false
    error_message = "force_destroy must default to false"
  }
}

# ---------- kms ----------

run "kms_key_rotates_and_lets_logs_and_alarms_use_it" {
  command = apply
  module {
    source = "./modules/kms"
  }
  assert {
    condition     = aws_kms_key.main.enable_key_rotation && aws_kms_alias.main.name == "alias/spendguard-test"
    error_message = "the key rotates yearly and has a readable alias"
  }
  assert {
    condition = toset([for s in jsondecode(aws_kms_key.main.policy).Statement : s.Sid]) == toset([
      "AccountIamPolicies", "CloudWatchLogs", "CloudWatchAlarmsToSns",
    ])
    error_message = "the key policy grants exactly the account, CloudWatch Logs, and CloudWatch alarms"
  }
}

# ---------- alerts ----------

run "alerts_keep_failures_in_a_queue" {
  command = apply
  module {
    source = "./modules/alerts"
  }

  assert {
    condition     = length(aws_sns_topic_subscription.email) == 0
    error_message = "no email subscription without an address"
  }
  assert {
    condition     = aws_sqs_queue.failures.message_retention_seconds == 1209600 && aws_sqs_queue.failures.sqs_managed_sse_enabled
    error_message = "the failure queue keeps messages 14 days, encrypted"
  }
  assert {
    condition     = jsondecode(aws_sqs_queue.failures.redrive_policy).maxReceiveCount == 5
    error_message = "messages that fail 5 times go to the dead letter queue"
  }
  assert {
    condition     = aws_sns_topic_subscription.queue.protocol == "sqs"
    error_message = "every alert must also be copied to the queue"
  }
}

run "alerts_email_is_optional" {
  command = apply
  module {
    source = "./modules/alerts"
  }
  variables {
    alert_email = "oncall@example.com"
  }
  assert {
    condition     = length(aws_sns_topic_subscription.email) == 1
    error_message = "an alert_email adds one email subscription"
  }
}

# ---------- ingest ----------

run "ingest_wires_lambda_glue_and_state_machine" {
  command = apply
  module {
    source = "./modules/ingest"
  }

  assert {
    condition     = aws_lambda_function.extract.runtime == "python3.12" && aws_lambda_function.extract.handler == "lambda_extract.handler.lambda_handler"
    error_message = "the Lambda must run the extract handler on Python 3.12"
  }
  assert {
    condition     = aws_lambda_function.extract.environment[0].variables.BUCKET == var.bucket_name
    error_message = "the Lambda must write to the lake bucket"
  }
  assert {
    condition     = !contains(keys(aws_lambda_function.extract.environment[0].variables), "PII_HASH_SALT")
    error_message = "the salt must come from Secrets Manager, never a plain environment variable"
  }
  assert {
    condition     = aws_lambda_function.extract.reserved_concurrent_executions == 5 && aws_lambda_function.extract.kms_key_arn == var.kms_key_arn
    error_message = "at most 5 extracts at once, matching the Map state"
  }
  assert {
    condition     = length(aws_lambda_function.extract.vpc_config) == 0
    error_message = "no VPC config without subnets"
  }
  assert {
    condition     = !strcontains(aws_sfn_state_machine.ingest.definition, "$${")
    error_message = "every placeholder in ingest.asl.json must be filled"
  }
  assert {
    condition     = strcontains(aws_sfn_state_machine.ingest.definition, "spendguard-test-dedupe-raw")
    error_message = "the state machine must start the Glue job"
  }
  assert {
    condition     = aws_glue_job.dedupe.default_arguments["--TABLES"] == jsonencode(["users", "transactions"])
    error_message = "the Glue job must get the table list"
  }
  assert {
    condition     = aws_scheduler_schedule.ingest.state == "DISABLED" && length(aws_cloudwatch_metric_alarm.no_successful_run) == 0
    error_message = "a disabled schedule has no staleness alarm"
  }
  assert {
    condition     = jsondecode(aws_scheduler_schedule.ingest.target[0].input).tables == ["users", "transactions"]
    error_message = "the schedule must pass the tables to the state machine"
  }
  assert {
    condition     = aws_secretsmanager_secret.source_dsn.name == "spendguard/dev/source-dsn"
    error_message = "secret names follow spendguard/<env>/<name>"
  }
}

run "iam_is_least_privilege" {
  command = apply
  module {
    source = "./modules/ingest"
  }

  # No policy may allow every action, or every action of a service.
  assert {
    condition = alltrue(flatten([
      for p in [aws_iam_role_policy.extract.policy, aws_iam_role_policy.glue.policy, aws_iam_role_policy.state_machine.policy, aws_iam_role_policy.scheduler.policy] : [
        for s in jsondecode(p).Statement : [for a in flatten([s.Action]) : a != "*" && !endswith(a, ":*")]
      ]
    ]))
    error_message = "no wildcard actions"
  }
  # The extract Lambda may only touch raw/ and state/.
  assert {
    condition = toset(flatten([
      for s in jsondecode(aws_iam_role_policy.extract.policy).Statement : flatten([s.Resource]) if s.Sid == "ReadWriteRawAndWatermarks"
    ])) == toset(["${var.bucket_arn}/raw/*", "${var.bucket_arn}/state/*"])
    error_message = "the Lambda may read and write raw/ and state/ only"
  }
  # Glue may write only curated/.
  assert {
    condition = alltrue(flatten([
      for s in jsondecode(aws_iam_role_policy.glue.policy).Statement : [
        for r in flatten([s.Resource]) : r == "${var.bucket_arn}/curated/*"
      ] if contains(flatten([s.Action]), "s3:PutObject")
    ]))
    error_message = "Glue may write curated/ only"
  }
  # Every role trusts only its own service, from this account.
  assert {
    condition = alltrue([
      for r in [aws_iam_role.extract, aws_iam_role.glue, aws_iam_role.state_machine, aws_iam_role.scheduler] :
      jsondecode(r.assume_role_policy).Statement[0].Condition.StringEquals["aws:SourceAccount"] == "123456789012"
    ])
    error_message = "every trust policy must check aws:SourceAccount"
  }
  assert {
    condition     = length(aws_iam_role_policy_attachment.extract_vpc) == 0
    error_message = "VPC permissions only when the Lambda runs in a VPC"
  }
}

run "ingest_in_a_vpc_with_schedule_on" {
  command = apply
  module {
    source = "./modules/ingest"
  }
  variables {
    lambda_subnet_ids         = ["subnet-1", "subnet-2"]
    lambda_security_group_ids = ["sg-1"]
    schedule_enabled          = true
  }
  assert {
    condition     = length(aws_lambda_function.extract.vpc_config) == 1 && length(aws_iam_role_policy_attachment.extract_vpc) == 1
    error_message = "subnets put the Lambda in the VPC with ENI permissions"
  }
  assert {
    condition     = aws_scheduler_schedule.ingest.state == "ENABLED" && length(aws_cloudwatch_metric_alarm.no_successful_run) == 1
    error_message = "an enabled schedule gets the staleness alarm"
  }
}
