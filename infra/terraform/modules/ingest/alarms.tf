# CloudWatch alarms that page through the alerts topic. The state machine
# already publishes its own failures, so these catch what it cannot: the
# scheduler not starting it, a Lambda error inside a retry, or failures piling
# up in the queue.

resource "aws_cloudwatch_metric_alarm" "ingest_failed" {
  alarm_name          = "${var.name_prefix}-ingest-failed"
  alarm_description   = "An ingest state machine run failed."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = aws_sfn_state_machine.ingest.arn }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alert_topic_arn]
}

resource "aws_cloudwatch_metric_alarm" "extract_errors" {
  alarm_name          = "${var.name_prefix}-extract-errors"
  alarm_description   = "The extract Lambda raised errors (it may still succeed on retry)."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.extract.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alert_topic_arn]
}

# Freshness, the cloud version of the local FreshnessSLABreach alert: if the
# schedule is on but nothing succeeded for an hour, data is stale.
resource "aws_cloudwatch_metric_alarm" "no_successful_run" {
  count               = var.schedule_enabled ? 1 : 0
  alarm_name          = "${var.name_prefix}-ingest-stale"
  alarm_description   = "No ingest run succeeded in the last hour."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsSucceeded"
  dimensions          = { StateMachineArn = aws_sfn_state_machine.ingest.arn }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [var.alert_topic_arn]
}
