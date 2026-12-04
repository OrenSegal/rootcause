variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "rootcause"
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-east-1"
}

variable "github_repository" {
  description = "owner/name of the repository that deploys this stack through GitHub OIDC."
  type        = string
  default     = "OrenSegal/rootcause"
}

variable "github_branch" {
  description = "The only branch whose workflows can assume the deploy role."
  type        = string
  default     = "main"
}

variable "create_github_oidc_provider" {
  description = "Create the GitHub OIDC provider. Set false if the account already has one."
  type        = bool
  default     = true
}

variable "image_tag" {
  description = "Tag of the telemetry and monitor images in ECR: a commit sha. Tags are immutable."
  type        = string
}

variable "enable_service" {
  description = "Run the public telemetry service (ALB and Fargate). False keeps only the monitor, for about 1 USD a month."
  type        = bool
  default     = true
}

variable "service_cpu" {
  description = "Fargate CPU units for the telemetry service."
  type        = number
  default     = 256
}

variable "service_memory" {
  description = "Fargate memory (MiB) for the telemetry service."
  type        = number
  default     = 512
}

variable "monitor_repositories" {
  description = "owner/name of each repository whose failed CI runs the monitor samples and scores."
  type        = list(string)
  default     = ["OrenSegal/rootcause"]

  validation {
    condition     = alltrue([for r in var.monitor_repositories : can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", r))])
    error_message = "Each entry must be owner/name."
  }
}

variable "monitor_sample_rate" {
  description = "Fraction of failed runs the monitor triages (0 to 1)."
  type        = number
  default     = 1

  validation {
    condition     = var.monitor_sample_rate > 0 && var.monitor_sample_rate <= 1
    error_message = "monitor_sample_rate must be in (0, 1]."
  }
}

variable "monitor_provider" {
  description = "Triage provider the monitor runs: rules (free) or anthropic."
  type        = string
  default     = "rules"

  validation {
    condition     = contains(["rules", "anthropic"], var.monitor_provider)
    error_message = "monitor_provider must be rules or anthropic."
  }
}

variable "monitor_schedule" {
  description = "EventBridge Scheduler expression for the monitor."
  type        = string
  default     = "cron(17 6 * * ? *)"
}

variable "github_token_secret_arn" {
  description = "ARN of a Secrets Manager secret that holds a read-only GitHub token. Only the reference is stored here."
  type        = string
}

variable "anthropic_api_key_secret_arn" {
  description = "ARN of a Secrets Manager secret with an Anthropic API key. Needed only when monitor_provider is anthropic."
  type        = string
  default     = ""
}

variable "alert_email" {
  description = "Email that receives monitor alerts and budget alerts. Empty for no subscription."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget. Alerts at 80% actual and 100% forecast."
  type        = number
  default     = 40
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 14
}

variable "state_bucket" {
  description = "Name of the S3 bucket that holds the Terraform state (from backend.hcl). The CI roles get access to it."
  type        = string
}
