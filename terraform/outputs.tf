output "ecr_repository_url" {
  description = "Push the Lambda image here."
  value       = aws_ecr_repository.this.repository_url
}

output "function_url" {
  description = "Base URL. Health at <url>healthz, MCP at <url>scenarios/<dir>/mcp."
  value       = aws_lambda_function_url.this.function_url
}

output "function_name" {
  value = aws_lambda_function.this.function_name
}

output "log_group" {
  value = aws_cloudwatch_log_group.this.name
}
