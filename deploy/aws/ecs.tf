resource "aws_ecs_cluster" "this" {
  name = var.name

  setting {
    name  = "containerInsights"
    value = "disabled" # Insights costs per metric; the ALB and log group are enough here.
  }
}

resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name       = aws_ecs_cluster.this.name
  capacity_providers = ["FARGATE", "FARGATE_SPOT"]

  default_capacity_provider_strategy {
    capacity_provider = "FARGATE_SPOT"
    weight            = 1
  }
}

# --- Telemetry service: the Dockerfile at the repository root, behind an ALB ---

resource "aws_ecs_task_definition" "telemetry" {
  count                    = var.enable_service ? 1 : 0
  family                   = "${var.name}-telemetry"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.service_cpu
  memory                   = var.service_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.telemetry_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name         = "telemetry"
    image        = "${aws_ecr_repository.this["telemetry"].repository_url}:${var.image_tag}"
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp" }]
    healthCheck = {
      command     = ["CMD", "python3", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz')"]
      interval    = 30
      timeout     = 5
      retries     = 3
      startPeriod = 20
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.telemetry.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "telemetry"
      }
    }
  }])
}

resource "aws_lb" "telemetry" {
  count                      = var.enable_service ? 1 : 0
  name                       = "${var.name}-telemetry"
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb[0].id]
  subnets                    = local.subnets
  drop_invalid_header_fields = true
  idle_timeout               = 120 # MCP streamable HTTP holds a request open while a tool runs.
}

resource "aws_lb_target_group" "telemetry" {
  count                = var.enable_service ? 1 : 0
  name                 = "${var.name}-telemetry"
  port                 = 8000
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = data.aws_vpc.default.id
  deregistration_delay = 15

  health_check {
    path                = "/healthz"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "http" {
  count             = var.enable_service ? 1 : 0
  load_balancer_arn = aws_lb.telemetry[0].arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.telemetry[0].arn
  }
}

resource "aws_ecs_service" "telemetry" {
  count                  = var.enable_service ? 1 : 0
  name                   = "telemetry"
  cluster                = aws_ecs_cluster.this.id
  task_definition        = aws_ecs_task_definition.telemetry[0].arn
  desired_count          = 1
  enable_execute_command = false
  propagate_tags         = "SERVICE"

  capacity_provider_strategy {
    capacity_provider = "FARGATE_SPOT"
    weight            = 1
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = local.subnets
    security_groups  = [aws_security_group.service[0].id]
    assign_public_ip = true # Pulls the image without a NAT gateway; inbound is the ALB only.
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.telemetry[0].arn
    container_name   = "telemetry"
    container_port   = 8000
  }

  depends_on = [aws_lb_listener.http]
}
