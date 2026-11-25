# terraform init -backend-config=envs/prod.backend.hcl -backend-config="bucket=<state bucket from bootstrap>"
key          = "spendguard/prod/terraform.tfstate"
region       = "us-east-1"
encrypt      = true
use_lockfile = true
