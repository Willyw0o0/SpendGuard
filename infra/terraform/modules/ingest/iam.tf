# One role per service, each with only what that service needs.
# Policies are written with jsonencode so they read like the JSON in the AWS
# console, and so terraform test can check them.

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id

  # Who may assume each role. The SourceAccount condition stops another
  # account's service from using our role (the "confused deputy" problem).
  assume = {
    for svc in ["lambda", "glue", "states", "scheduler"] : svc => jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Principal = { Service = "${svc}.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
      }]
    })
  }

  # X-Ray has no resource level permissions, so "*" is the only option.
  xray_statement = {
    Sid      = "XRayTraces"
    Effect   = "Allow"
    Action   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"]
    Resource = "*"
  }

  extract_policy = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteOwnLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.extract.arn}:*"
      },
      {
        # The watermark read needs ListBucket, or a missing file looks like
        # "access denied" instead of "not found".
        Sid      = "ListLake"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = var.bucket_arn
      },
      {
        Sid      = "ReadWriteRawAndWatermarks"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${var.bucket_arn}/raw/*", "${var.bucket_arn}/state/*"]
      },
      {
        Sid      = "ReadSecrets"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = [aws_secretsmanager_secret.source_dsn.arn, aws_secretsmanager_secret.pii_salt.arn]
      },
      {
        Sid      = "UseDataKey"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = var.kms_key_arn
      },
      {
        Sid      = "SendFailedRuns"
        Effect   = "Allow"
        Action   = "sqs:SendMessage"
        Resource = var.failure_queue_arn
      },
      local.xray_statement,
    ]
  }

  glue_policy = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListLake"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = var.bucket_arn
      },
      {
        Sid      = "ReadRawAndScript"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = ["${var.bucket_arn}/raw/*", "${var.bucket_arn}/scripts/*"]
      },
      {
        # overwrite mode deletes the old Parquet files first
        Sid      = "WriteCurated"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${var.bucket_arn}/curated/*"
      },
      {
        # AssociateKmsKey lets Glue encrypt its log streams with our key.
        Sid      = "WriteOwnLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:AssociateKmsKey"]
        Resource = "${aws_cloudwatch_log_group.glue.arn}:*"
      },
      {
        Sid      = "UseDataKey"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]
        Resource = var.kms_key_arn
      },
    ]
  }

  state_machine_policy = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "InvokeExtract"
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = [aws_lambda_function.extract.arn, "${aws_lambda_function.extract.arn}:*"]
      },
      {
        # startJobRun.sync polls the run until it ends, and stops it on timeout.
        Sid      = "RunGlueJob"
        Effect   = "Allow"
        Action   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"]
        Resource = aws_glue_job.dedupe.arn
      },
      {
        Sid      = "PublishAlerts"
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = var.alert_topic_arn
      },
      {
        Sid      = "EncryptAlerts"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = var.kms_key_arn
      },
      {
        # Step Functions log delivery only supports "*" (AWS documented requirement).
        Sid    = "DeliverLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery",
          "logs:DeleteLogDelivery", "logs:ListLogDeliveries", "logs:PutResourcePolicy",
          "logs:DescribeResourcePolicies", "logs:DescribeLogGroups",
        ]
        Resource = "*"
      },
      local.xray_statement,
    ]
  }

  scheduler_policy = {
    Version = "2012-10-17"
    Statement = [{
      Sid      = "StartIngest"
      Effect   = "Allow"
      Action   = "states:StartExecution"
      Resource = aws_sfn_state_machine.ingest.arn
    }]
  }
}

# ---------- extract Lambda ----------

resource "aws_iam_role" "extract" {
  name               = "${var.name_prefix}-extract"
  assume_role_policy = local.assume["lambda"]
}

resource "aws_iam_role_policy" "extract" {
  name   = "extract"
  role   = aws_iam_role.extract.id
  policy = jsonencode(local.extract_policy)
}

# Only inside a VPC: lets Lambda create its network interfaces.
resource "aws_iam_role_policy_attachment" "extract_vpc" {
  count      = length(var.lambda_subnet_ids) > 0 ? 1 : 0
  role       = aws_iam_role.extract.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

# ---------- Glue ----------

resource "aws_iam_role" "glue" {
  name               = "${var.name_prefix}-glue"
  assume_role_policy = local.assume["glue"]
}

# The AWS managed base policy every Glue job needs (Glue service calls,
# CloudWatch metrics). Data access is only through the inline policy below.
resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

resource "aws_iam_role_policy" "glue" {
  name   = "lake-access"
  role   = aws_iam_role.glue.id
  policy = jsonencode(local.glue_policy)
}

# ---------- Step Functions ----------

resource "aws_iam_role" "state_machine" {
  name               = "${var.name_prefix}-ingest-sfn"
  assume_role_policy = local.assume["states"]
}

resource "aws_iam_role_policy" "state_machine" {
  name   = "ingest"
  role   = aws_iam_role.state_machine.id
  policy = jsonencode(local.state_machine_policy)
}

# ---------- Scheduler ----------

resource "aws_iam_role" "scheduler" {
  name               = "${var.name_prefix}-scheduler"
  assume_role_policy = local.assume["scheduler"]
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "start-ingest"
  role   = aws_iam_role.scheduler.id
  policy = jsonencode(local.scheduler_policy)
}
