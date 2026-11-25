output "extract_function_name" {
  value = aws_lambda_function.extract.function_name
}

output "glue_job_name" {
  value = aws_glue_job.dedupe.name
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.ingest.arn
}

output "source_dsn_secret_name" {
  value = aws_secretsmanager_secret.source_dsn.name
}

output "pii_salt_secret_name" {
  value = aws_secretsmanager_secret.pii_salt.name
}
