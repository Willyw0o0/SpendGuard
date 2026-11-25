output "bucket_name" {
  value = module.data_lake.bucket_name
}

output "state_machine_arn" {
  value = module.ingest.state_machine_arn
}

output "extract_function_name" {
  value = module.ingest.extract_function_name
}

output "glue_job_name" {
  value = module.ingest.glue_job_name
}

output "failure_queue_url" {
  value = module.alerts.queue_url
}

output "secrets_to_fill" {
  description = "Store values in these with aws secretsmanager put-secret-value (see README)."
  value       = [module.ingest.source_dsn_secret_name, module.ingest.pii_salt_secret_name]
}
