variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Name for the ECR repository, Lambda function, role and log group."
  type        = string
  default     = "rootcause-triage"
}

variable "image_tag" {
  description = "Tag of the image pushed to the ECR repository. It must exist before the function is created. The repository is IMMUTABLE, so use a unique tag (a git SHA), never latest."
  type        = string
}

variable "architecture" {
  description = "arm64 or x86_64. Must match the docker build --platform (linux/arm64 or linux/amd64)."
  type        = string
  default     = "arm64"

  validation {
    condition     = contains(["arm64", "x86_64"], var.architecture)
    error_message = "architecture must be arm64 or x86_64."
  }
}

variable "memory_mb" {
  description = "Lambda memory in MB. CPU scales with it."
  type        = number
  default     = 1024
}

variable "timeout_seconds" {
  description = "Lambda timeout per request. Reading one real run took 6 to 20 seconds locally."
  type        = number
  default     = 90
}

variable "reserved_concurrency" {
  description = "Caps concurrent instances, and so the bill, for a public URL. -1 removes the cap. Lambda keeps at least 100 units unreserved, so an account whose concurrency quota is below 105 (new accounts often start at 10) must set -1."
  type        = number
  default     = 2
}

variable "public_url" {
  description = "true: anyone can open the page, which needs alert_email. false: callers must sign requests with SigV4 (AWS_IAM)."
  type        = bool
  default     = false
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 14
}

variable "per_ip_hour" {
  description = "Runs one address may triage per hour."
  type        = number
  default     = 10
}

variable "per_day" {
  description = "Runs triaged per day by everyone together. Protects the GitHub token's rate limit."
  type        = number
  default     = 300
}

variable "model_per_day" {
  description = "Model answers per day. With model_budget_usd it bounds model spend. 0 turns the model off, which needs no model key and costs nothing beyond Lambda."
  type        = number
  default     = 0
}

variable "model_budget_usd" {
  description = "Spend limit for one model answer."
  type        = number
  default     = 0.05
}

variable "alert_email" {
  description = "Email for the monthly AWS budget warning. Empty creates no budget, which is refused for a public URL or a model-on deploy."
  type        = string
  default     = ""

  validation {
    condition     = var.alert_email != "" || (!var.public_url && var.model_per_day == 0)
    error_message = "Set alert_email when public_url is true or model_per_day is above 0: a deploy that can spend money must have a budget alert."
  }
}

variable "monthly_budget_usd" {
  type    = string
  default = "5"
}
