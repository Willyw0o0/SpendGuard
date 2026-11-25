# Prod: every 15 minutes to meet the 15 minute freshness requirement (NFR-1),
# longer retention, and nothing deleted by accident.
environment              = "prod"
lambda_memory_mb         = 1024
lambda_timeout_seconds   = 900
glue_workers             = 4
schedule_expression      = "rate(15 minutes)"
schedule_enabled         = false # turn on after the secrets have values
raw_retention_days       = 400   # 13 months, enough for a year over year comparison
log_retention_days       = 90
secret_recovery_days     = 30
force_destroy_bucket     = false
kms_deletion_window_days = 30
# lambda_subnet_ids         = ["subnet-...", "subnet-..."]  # private subnets that reach RDS
# lambda_security_group_ids = ["sg-..."]
# alert_email               = "oncall@example.com"
