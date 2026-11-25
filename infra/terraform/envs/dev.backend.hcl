# terraform init -backend-config=envs/dev.backend.hcl -backend-config="bucket=<state bucket from bootstrap>"
key          = "spendguard/dev/terraform.tfstate"
region       = "us-east-1"
encrypt      = true
use_lockfile = true
