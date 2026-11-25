# Where failures go.
#
# SNS topic: the Step Functions failure branch and the CloudWatch alarms
# publish here. An optional email subscription tells a person.
#
# SQS queue: keeps every failure message for 14 days, so nothing is lost if
# nobody reads the email. It receives two things:
#   1. a copy of every SNS alert (subscription below)
#   2. failed asynchronous runs of the extract Lambda (for example a manual
#      backfill started with --invocation-type Event), with the original event
# A second queue catches messages that fail to be processed 5 times.

resource "aws_sns_topic" "alerts" {
  name              = "${var.name_prefix}-alerts"
  kms_master_key_id = var.kms_key_arn # our key, so CloudWatch alarms can publish
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email" # AWS emails a confirmation link first
  endpoint  = var.alert_email
}

resource "aws_sqs_queue" "failures_dlq" {
  name                      = "${var.name_prefix}-failures-dlq"
  message_retention_seconds = 1209600 # 14 days, the SQS maximum
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "failures" {
  name                      = "${var.name_prefix}-failures"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.failures_dlq.arn
    maxReceiveCount     = 5
  })
}

resource "aws_sns_topic_subscription" "queue" {
  topic_arn            = aws_sns_topic.alerts.arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.failures.arn
  raw_message_delivery = true
}

# Let only our topic write to the queue.
resource "aws_sqs_queue_policy" "failures" {
  queue_url = aws_sqs_queue.failures.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowAlertsTopic"
      Effect    = "Allow"
      Principal = { Service = "sns.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.failures.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_sns_topic.alerts.arn } }
    }]
  })
}
