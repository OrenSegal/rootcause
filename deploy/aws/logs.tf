resource "aws_cloudwatch_log_group" "telemetry" {
  name              = "/ecs/${var.name}/telemetry"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "monitor" {
  name              = "/ecs/${var.name}/monitor"
  retention_in_days = var.log_retention_days
}
