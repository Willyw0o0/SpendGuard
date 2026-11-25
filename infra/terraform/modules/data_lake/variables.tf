variable "name_prefix" {
  description = "Prefix for every resource name, for example spendguard-dev."
  type        = string
}

variable "account_id" {
  description = "AWS account id. Added to the bucket name because bucket names are global."
  type        = string
}

variable "raw_retention_days" {
  description = "Days to keep files in raw/. Curated Parquet is rebuilt from raw, so raw is the record."
  type        = number
}

variable "force_destroy" {
  description = "Allow terraform destroy to delete a bucket that still has files. True only in dev."
  type        = bool
  default     = false
}

variable "kms_key_arn" {
  description = "Customer managed key from the kms module."
  type        = string
}
