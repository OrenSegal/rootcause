# --- Online-eval monitor: a scheduled Fargate task. It samples failed CI runs, triages
# them, labels the resolved ones, and alerts on a regression. The ledger lives in S3. ---

resource "aws_s3_bucket" "ledger" {
  bucket_prefix = "${var.name}-monitor-ledger-"
  force_destroy = false
}

resource "aws_s3_bucket_versioning" "ledger" {
  bucket = aws_s3_bucket.ledger.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "ledger" {
  bucket = aws_s3_bucket.ledger.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "ledger" {
  bucket                  = aws_s3_bucket.ledger.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "ledger" {
  bucket = aws_s3_bucket.ledger.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "ledger" {
  bucket = aws_s3_bucket.ledger.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }
}

resource "aws_s3_bucket_policy" "ledger_tls_only" {
  bucket = aws_s3_bucket.ledger.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.ledger.arn, "${aws_s3_bucket.ledger.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.ledger]
}

resource "aws_sns_topic" "alerts" {
  name = "${var.name}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

locals {
  monitor_secrets = concat(
    [{ name = "GH_TOKEN", valueFrom = var.github_token_secret_arn }],
    var.anthropic_api_key_secret_arn == "" ? [] : [
      { name = "ANTHROPIC_API_KEY", valueFrom = var.anthropic_api_key_secret_arn }
    ],
  )
  secret_arns = compact([var.github_token_secret_arn, var.anthropic_api_key_secret_arn])
}

resource "aws_ecs_task_definition" "monitor" {
  family                   = "${var.name}-monitor"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.monitor_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name      = "monitor"
    image     = "${aws_ecr_repository.this["monitor"].repository_url}:${var.image_tag}"
    essential = true
    environment = [
      { name = "LEDGER_URI", value = "s3://${aws_s3_bucket.ledger.id}/ledger.jsonl" },
      { name = "MONITOR_REPOS", value = join(" ", var.monitor_repositories) },
      { name = "SAMPLE_RATE", value = tostring(var.monitor_sample_rate) },
      { name = "PROVIDER", value = var.monitor_provider },
      { name = "SNS_TOPIC_ARN", value = aws_sns_topic.alerts.arn },
      { name = "AWS_REGION", value = var.region },
    ]
    secrets = local.monitor_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.monitor.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "monitor"
      }
    }
  }])

  lifecycle {
    precondition {
      condition     = var.monitor_provider != "anthropic" || var.anthropic_api_key_secret_arn != ""
      error_message = "monitor_provider = anthropic needs anthropic_api_key_secret_arn."
    }
  }
}

resource "aws_scheduler_schedule" "monitor" {
  name                         = "${var.name}-monitor"
  schedule_expression          = var.monitor_schedule
  schedule_expression_timezone = "UTC"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.this.arn
    role_arn = aws_iam_role.scheduler.arn

    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.monitor.arn_without_revision
      task_count          = 1

      capacity_provider_strategy {
        capacity_provider = "FARGATE_SPOT"
        weight            = 1
      }

      network_configuration {
        subnets          = local.subnets
        security_groups  = [aws_security_group.monitor.id]
        assign_public_ip = true
      }
    }

    retry_policy {
      maximum_retry_attempts       = 2
      maximum_event_age_in_seconds = 3600
    }
  }
}

# A task that crashes (exit other than 0 or 1) never reaches SNS from the script, so
# EventBridge reports every stopped monitor task with a non-zero exit code too.
resource "aws_cloudwatch_event_rule" "monitor_failed" {
  name        = "${var.name}-monitor-failed"
  description = "The monitor task stopped with a non-zero exit code"
  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn        = [aws_ecs_cluster.this.arn]
      lastStatus        = ["STOPPED"]
      taskDefinitionArn = [{ prefix = aws_ecs_task_definition.monitor.arn_without_revision }]
      containers        = { exitCode = [{ anything-but = [0, 1] }] }
    }
  })
}

resource "aws_cloudwatch_event_target" "monitor_failed" {
  rule = aws_cloudwatch_event_rule.monitor_failed.name
  arn  = aws_sns_topic.alerts.arn
}

resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "EventBridgePublish"
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.alerts.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.monitor_failed.arn } }
      },
      {
        Sid       = "BudgetsPublish"
        Effect    = "Allow"
        Principal = { Service = "budgets.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alerts.arn
        Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}
