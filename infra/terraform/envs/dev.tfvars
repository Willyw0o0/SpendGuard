# Dev: small and cheap. Data may be thrown away.
environment              = "dev"
lambda_memory_mb         = 512
lambda_timeout_seconds   = 300
glue_workers             = 2
schedule_expression      = "rate(1 hour)"
schedule_enabled         = false # turn on after the secrets have values
raw_retention_days       = 30
log_retention_days       = 14
secret_recovery_days     = 0 # delete secrets at once on destroy
force_destroy_bucket     = true
kms_deletion_window_days = 7
