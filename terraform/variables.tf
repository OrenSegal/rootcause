variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Name for the ECR repository, Lambda function, role and log group."
  type        = string
  default     = "rootcause-telemetry"
}

variable "image_tag" {
  description = "Tag of the image pushed to the ECR repository. It must exist before the function is created."
  type        = string
  default     = "latest"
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
  default     = 512
}

variable "timeout_seconds" {
  description = "Lambda timeout per request."
  type        = number
  default     = 30
}

variable "reserved_concurrency" {
  description = "Caps concurrent instances, and so the bill, for a public URL. -1 removes the cap. Lambda keeps at least 100 units unreserved, so an account whose concurrency quota is below 105 (new accounts often start at 10) must set -1."
  type        = number
  default     = 5
}

variable "public_url" {
  description = "true: the Function URL needs no auth (the server is read-only fixture data). false: callers must sign requests with SigV4 (AWS_IAM)."
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 14
}
