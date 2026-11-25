# The serverless ingest from pipelines/aws, as AWS resources:
#   EventBridge Scheduler -> Step Functions -> Lambda (per table) -> Glue
# IAM roles are in iam.tf, alarms in alarms.tf.

locals {
  extract_name = "${var.name_prefix}-extract"
  glue_name    = "${var.name_prefix}-dedupe-raw"
  sfn_name     = "${var.name_prefix}-ingest"
}

# ---------- secrets ----------
# Terraform creates the empty secrets. A person stores the values once with
# the AWS CLI (see infra/terraform/README.md), so they never enter Terraform
# state or this repository.

resource "aws_secretsmanager_secret" "source_dsn" {
  name                    = "spendguard/${var.environment}/source-dsn"
  description             = "libpq connection string for the RDS app database (read only user)."
  recovery_window_in_days = var.secret_recovery_days
  kms_key_id              = var.kms_key_arn
  # checkov:skip=CKV2_AWS_57:Rotating the RDS password needs a rotation Lambda for RDS. Planned, see docs/design/028.
}

resource "aws_secretsmanager_secret" "pii_salt" {
  name                    = "spendguard/${var.environment}/pii-hash-salt"
  description             = "Salt for hashing card numbers. Must match the warehouse loader's PII_HASH_SALT."
  recovery_window_in_days = var.secret_recovery_days
  kms_key_id              = var.kms_key_arn
  # checkov:skip=CKV2_AWS_57:The salt must never rotate. A new salt changes every card hash and breaks joins.
}

# ---------- Lambda: incremental extract ----------

resource "aws_cloudwatch_log_group" "extract" {
  name              = "/aws/lambda/${local.extract_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_lambda_function" "extract" {
  # checkov:skip=CKV_AWS_116:Step Functions calls it synchronously and retries. Async calls use the on_failure destination below, the newer form of a DLQ.
  # checkov:skip=CKV_AWS_272:Code signing needs a signer profile and a signed build. Listed as next work in docs/design/028.
  function_name = local.extract_name
  description   = "Incremental extract of one app table to s3://${var.bucket_name}/raw/"
  role          = aws_iam_role.extract.arn
  runtime       = "python3.12"
  handler       = "lambda_extract.handler.lambda_handler"
  architectures = ["x86_64"] # psycopg is packaged for manylinux x86_64
  memory_size   = var.lambda_memory_mb
  timeout       = var.lambda_timeout_seconds
  kms_key_arn   = var.kms_key_arn # encrypts the environment variables

  filename = var.lambda_zip_path
  # Redeploy only when the zip changes. The zip may not exist during plan only
  # checks (CI validate, terraform test), so fall back to no hash.
  source_code_hash = fileexists(var.lambda_zip_path) ? filebase64sha256(var.lambda_zip_path) : null

  # At most 5 at once, the same as the Map state, so the database never sees
  # more than 5 extract connections.
  reserved_concurrent_executions = 5

  environment {
    variables = {
      BUCKET                = var.bucket_name
      SOURCE_DSN_SECRET_ARN = aws_secretsmanager_secret.source_dsn.arn
      PII_SALT_SECRET_ARN   = aws_secretsmanager_secret.pii_salt.arn
      SAFETY_LAG_SECONDS    = "10"
    }
  }

  # Run inside the VPC only when subnets are given (needed to reach RDS).
  dynamic "vpc_config" {
    for_each = length(var.lambda_subnet_ids) > 0 ? [1] : []
    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = var.lambda_security_group_ids
    }
  }

  tracing_config {
    mode = "Active" # X-Ray traces show time spent in Postgres and S3
  }

  depends_on = [aws_cloudwatch_log_group.extract]
}

# Asynchronous runs (manual backfills) retry twice, then land in the failure queue.
resource "aws_lambda_function_event_invoke_config" "extract" {
  function_name          = aws_lambda_function.extract.function_name
  maximum_retry_attempts = 2
  destination_config {
    on_failure {
      destination = var.failure_queue_arn
    }
  }
}

# ---------- Glue: dedupe raw to curated Parquet ----------

resource "aws_s3_object" "glue_script" {
  bucket = var.bucket_name
  key    = "scripts/dedupe_raw_job.py"
  source = var.glue_script_path
  etag   = filemd5(var.glue_script_path) # upload again when the file changes
}

resource "aws_cloudwatch_log_group" "glue" {
  name              = "/aws-glue/jobs/${local.glue_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_glue_security_configuration" "ingest" {
  name = "${var.name_prefix}-glue"
  encryption_configuration {
    s3_encryption {
      s3_encryption_mode = "SSE-KMS"
      kms_key_arn        = var.kms_key_arn
    }
    cloudwatch_encryption {
      cloudwatch_encryption_mode = "SSE-KMS"
      kms_key_arn                = var.kms_key_arn
    }
    job_bookmarks_encryption {
      job_bookmarks_encryption_mode = "CSE-KMS"
      kms_key_arn                   = var.kms_key_arn
    }
  }
}

resource "aws_glue_job" "dedupe" {
  name                   = local.glue_name
  description            = "Keep the newest version of each key in raw/ and write curated/ Parquet."
  role_arn               = aws_iam_role.glue.arn
  glue_version           = "4.0" # Spark 3.3, Python 3.10
  worker_type            = "G.1X"
  number_of_workers      = var.glue_workers
  timeout                = 30 # minutes
  security_configuration = aws_glue_security_configuration.ingest.name

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.bucket_name}/${aws_s3_object.glue_script.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--continuous-log-logGroup"          = aws_cloudwatch_log_group.glue.name
    "--BUCKET"                           = var.bucket_name
    "--TABLES"                           = jsonencode(var.tables)
  }

  # One run at a time. The state machine retries if a run is still going.
  execution_property {
    max_concurrent_runs = 1
  }
}

# ---------- Step Functions ----------

resource "aws_cloudwatch_log_group" "state_machine" {
  # The /aws/vendedlogs/ prefix avoids the CloudWatch resource policy size limit.
  name              = "/aws/vendedlogs/states/${local.sfn_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_sfn_state_machine" "ingest" {
  # checkov:skip=CKV_AWS_285:Logging level ERROR without execution data on purpose, so table rows never reach the logs.
  name     = local.sfn_name
  role_arn = aws_iam_role.state_machine.arn
  # The same JSON file the Python tests check. templatefile fills the four ${...} values.
  definition = templatefile(var.state_machine_template_path, {
    extract_function_arn = aws_lambda_function.extract.arn
    glue_job_name        = aws_glue_job.dedupe.name
    bucket               = var.bucket_name
    alert_topic_arn      = var.alert_topic_arn
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.state_machine.arn}:*"
    include_execution_data = false # rows never reach the logs
    level                  = "ERROR"
  }

  tracing_configuration {
    enabled = true
  }
}

# ---------- schedule ----------

resource "aws_scheduler_schedule" "ingest" {
  # checkov:skip=CKV_AWS_297:The schedule input is only the list of table names, nothing sensitive.
  name                = "${var.name_prefix}-ingest"
  description         = "Start the ingest state machine for every table."
  schedule_expression = var.schedule_expression
  state               = var.schedule_enabled ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_sfn_state_machine.ingest.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ tables = var.tables })
    retry_policy {
      maximum_retry_attempts = 2
    }
  }
}
