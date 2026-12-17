# The paste-a-run page (rootcause web) as a Lambda container image behind a Function URL.
# Not applied to any account yet; see terraform/README.md.

locals {
  url_auth = var.public_url ? "NONE" : "AWS_IAM"
}

resource "aws_ecr_repository" "this" {
  name                 = var.name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "this" {
  repository = aws_ecr_repository.this.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 5 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
      action       = { type = "expire" }
    }]
  })
}

# Created before the function so Lambda does not make its own log group without retention.
resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.name}"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "this" {
  name               = var.name
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

# Request counters, so the rate limit and the model's daily cap hold across instances.
resource "aws_dynamodb_table" "quota" {
  name         = "${var.name}-quota"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "key"

  attribute {
    name = "key"
    type = "S"
  }

  ttl {
    attribute_name = "expires"
    enabled        = true
  }
}

data "aws_caller_identity" "this" {}

locals {
  # SecureString parameters the owner creates by hand, so no secret enters Terraform state.
  github_param    = "/${var.name}/github-token"
  anthropic_param = "/${var.name}/anthropic-api-key"
  param_arn       = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.this.account_id}:parameter"
}

# Least privilege: its own log group, one counter update, its two parameters. The image
# pull from ECR is done by the Lambda service, not this role.
data "aws_iam_policy_document" "logs" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.this.arn}:*"]
  }
  statement {
    actions   = ["dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.quota.arn]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = ["${local.param_arn}${local.github_param}", "${local.param_arn}${local.anthropic_param}"]
  }
}

resource "aws_iam_role_policy" "logs" {
  name   = "logs"
  role   = aws_iam_role.this.id
  policy = data.aws_iam_policy_document.logs.json
}

resource "aws_lambda_function" "this" {
  function_name                  = var.name
  role                           = aws_iam_role.this.arn
  package_type                   = "Image"
  image_uri                      = "${aws_ecr_repository.this.repository_url}:${var.image_tag}"
  architectures                  = [var.architecture]
  memory_size                    = var.memory_mb
  timeout                        = var.timeout_seconds
  reserved_concurrent_executions = var.reserved_concurrency

  environment {
    variables = {
      # Lambda Web Adapter: forward to the port the image's CMD listens on, and wait for
      # /healthz before the first request.
      AWS_LWA_PORT                 = "8000"
      AWS_LWA_READINESS_CHECK_PATH = "/healthz"
      ROOTCAUSE_QUOTA_TABLE        = aws_dynamodb_table.quota.name
      ROOTCAUSE_PER_IP_HOUR        = var.per_ip_hour
      ROOTCAUSE_PER_DAY            = var.per_day
      ROOTCAUSE_MODEL_PER_DAY      = var.model_per_day
      ROOTCAUSE_MODEL_BUDGET_USD   = var.model_budget_usd
      GH_TOKEN_PARAM               = local.github_param
      ANTHROPIC_API_KEY_PARAM      = local.anthropic_param
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.this.name
  }

  depends_on = [aws_iam_role_policy.logs]
}

resource "aws_lambda_function_url" "this" {
  function_name      = aws_lambda_function.this.function_name
  authorization_type = local.url_auth
}

# A public Function URL needs both permissions (AWS docs, "Control access to Lambda
# function URLs"); without them every call gets 403.
resource "aws_lambda_permission" "url" {
  count                  = var.public_url ? 1 : 0
  statement_id           = "PublicFunctionUrl"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.this.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "invoke" {
  count                    = var.public_url ? 1 : 0
  statement_id             = "PublicFunctionUrlInvoke"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.this.function_name
  principal                = "*"
  invoked_via_function_url = true
}

# An email when the account's monthly bill passes the limit. It warns; it does not stop.
resource "aws_budgets_budget" "monthly" {
  count        = var.alert_email == "" ? 0 : 1
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
