# Plans the stack against a mocked AWS provider: no account and no credentials needed.
# Run: terraform init -backend=false && terraform test

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
  mock_data "aws_subnets" {
    defaults = {
      ids = ["subnet-aaaa", "subnet-bbbb"]
    }
  }
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = {
      arn                  = "arn:aws:ecs:us-east-1:123456789012:task-definition/rootcause-monitor:1"
      arn_without_revision = "arn:aws:ecs:us-east-1:123456789012:task-definition/rootcause-monitor"
    }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    }
  }
  mock_resource "aws_ecs_cluster" {
    defaults = {
      arn = "arn:aws:ecs:us-east-1:123456789012:cluster/rootcause"
    }
  }
  mock_resource "aws_cloudwatch_event_rule" {
    defaults = {
      arn = "arn:aws:events:us-east-1:123456789012:rule/rootcause-monitor-failed"
    }
  }
}

variables {
  state_bucket            = "example-tfstate"
  image_tag               = "0123456789abcdef0123456789abcdef01234567"
  github_token_secret_arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:rootcause/github-token-AbCdEf"
}

run "full_stack" {
  command = plan

  assert {
    condition     = length(aws_ecs_service.telemetry) == 1 && length(aws_lb.telemetry) == 1
    error_message = "The telemetry service and its ALB are planned."
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.ledger.block_public_acls && aws_s3_bucket_public_access_block.ledger.restrict_public_buckets
    error_message = "The ledger bucket blocks public access."
  }

  assert {
    condition     = aws_s3_bucket_versioning.ledger.versioning_configuration[0].status == "Enabled"
    error_message = "The ledger bucket is versioned."
  }

  assert {
    condition     = [for s in local.monitor_secrets : s.name] == ["GH_TOKEN"]
    error_message = "The monitor gets only the GitHub token secret with the rules provider."
  }

  assert {
    condition     = aws_scheduler_schedule.monitor.schedule_expression == "cron(17 6 * * ? *)"
    error_message = "The monitor runs daily."
  }
}

run "monitor_only" {
  command = plan

  variables {
    enable_service = false
  }

  assert {
    condition     = length(aws_ecs_service.telemetry) == 0 && length(aws_lb.telemetry) == 0
    error_message = "enable_service = false removes the ALB and the service."
  }

  assert {
    condition     = output.telemetry_url == null
    error_message = "No URL without the service."
  }
}

run "anthropic_needs_a_key" {
  command = plan

  variables {
    monitor_provider = "anthropic"
  }

  expect_failures = [aws_ecs_task_definition.monitor]
}

run "bad_repo_rejected" {
  command = plan

  variables {
    monitor_repositories = ["not-a-repo"]
  }

  expect_failures = [var.monitor_repositories]
}
