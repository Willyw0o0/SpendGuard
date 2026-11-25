variable "name_prefix" {
  description = "Prefix for every resource name, for example spendguard-dev."
  type        = string
}

variable "alert_email" {
  description = "Email address for failure alerts. Empty means no email subscription."
  type        = string
  default     = ""
}

variable "kms_key_arn" {
  description = "Customer managed key from the kms module."
  type        = string
}
