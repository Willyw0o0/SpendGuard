output "topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "queue_arn" {
  value = aws_sqs_queue.failures.arn
}

output "queue_url" {
  value = aws_sqs_queue.failures.id
}
