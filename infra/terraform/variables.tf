variable "name" {
  type    = string
  default = "cloud-conscience"
}

variable "alert_email" {
  type        = string
  description = "Where the weekly report and budget alerts go (never commit your real address; use a tfvars file)."
}

variable "owner_tag" {
  type    = string
  default = "platform"
}

variable "home_region" {
  type    = string
  default = "us-east-1"
}

variable "regions" {
  type        = list(string)
  description = "Regions to scan. Keep to the ones where you actually run or pay for things."
  default     = ["us-east-1", "eu-west-1", "eu-central-1", "us-west-2"]
}

variable "model_id" {
  type        = string
  description = "Bedrock inference profile id for the small summarising model."
  default     = "us.anthropic.claude-haiku-5-5"
}

variable "foundation_model_id" {
  type    = string
  default = "anthropic.claude-haiku-5-5"
}

variable "enable_llm" {
  type    = bool
  default = true
}

variable "schedule" {
  type    = string
  default = "cron(0 6 ? * MON *)"
}

variable "schedule_enabled" {
  type    = bool
  default = true
}

variable "report_retention_days" {
  type    = number
  default = 90
}

variable "self_budget_usd" {
  type    = number
  default = 5
}

variable "mail_from" {
  type        = string
  default     = ""
  description = "An address or domain identity verified in SES. Empty means plain text email through SNS."
}

variable "mail_region" {
  type        = string
  default     = "us-east-1"
  description = "The region where mail_from is verified."
}

variable "agent_space_id" {
  type        = string
  default     = ""
  description = "AWS DevOps agent space id, so the email can show agent scores and usage. Optional."
}
