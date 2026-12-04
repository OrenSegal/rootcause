# The default VPC and its public subnets. Tasks get public IPs, so no NAT gateway
# (about 32 USD a month) is needed. Inbound traffic to the service comes only from the ALB.
data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }

  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  subnets    = sort(data.aws_subnets.default.ids)
}

resource "aws_security_group" "alb" {
  count       = var.enable_service ? 1 : 0
  name        = "${var.name}-alb"
  description = "Public HTTP to the telemetry ALB"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  count             = var.enable_service ? 1 : 0
  security_group_id = aws_security_group.alb[0].id
  description       = "HTTP from anywhere"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "alb_to_service" {
  count                        = var.enable_service ? 1 : 0
  security_group_id            = aws_security_group.alb[0].id
  description                  = "To the telemetry tasks only"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = aws_security_group.service[0].id
}

resource "aws_security_group" "service" {
  count       = var.enable_service ? 1 : 0
  name        = "${var.name}-telemetry"
  description = "Telemetry tasks: inbound from the ALB only"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "service_from_alb" {
  count                        = var.enable_service ? 1 : 0
  security_group_id            = aws_security_group.service[0].id
  description                  = "From the ALB"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = aws_security_group.alb[0].id
}

resource "aws_vpc_security_group_egress_rule" "service_https" {
  count             = var.enable_service ? 1 : 0
  security_group_id = aws_security_group.service[0].id
  description       = "HTTPS out, to pull the image from ECR"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_security_group" "monitor" {
  name        = "${var.name}-monitor"
  description = "Monitor task: no inbound, HTTPS out to GitHub, S3, SNS and ECR"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_egress_rule" "monitor_https" {
  security_group_id = aws_security_group.monitor.id
  description       = "HTTPS out"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}
