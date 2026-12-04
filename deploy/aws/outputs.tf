output "telemetry_url" {
  description = "Health check URL of the telemetry service, or null when enable_service is false."
  value       = var.enable_service ? "http://${aws_lb.telemetry[0].dns_name}/healthz" : null
}

output "ecr_repositories" {
  description = "ECR repository URL per image."
  value       = { for k, r in aws_ecr_repository.this : k => r.repository_url }
}

output "ledger_bucket" {
  description = "S3 bucket that holds the monitor ledger."
  value       = aws_s3_bucket.ledger.id
}

output "alerts_topic_arn" {
  description = "SNS topic for monitor and budget alerts."
  value       = aws_sns_topic.alerts.arn
}

output "github_deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN repository variable."
  value       = aws_iam_role.github_deploy.arn
}

output "github_plan_role_arn" {
  description = "Set as the AWS_PLAN_ROLE_ARN repository variable."
  value       = aws_iam_role.github_plan.arn
}
