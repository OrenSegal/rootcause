# rootcause on AWS

**Status: not applied yet.** This stack passes `terraform validate` and a mocked `terraform test` plan. Nobody has applied it to an AWS account. Do not describe it as a production deployment until the deploy workflow has applied it and the health check has passed.

This directory deploys two parts of rootcause to AWS with Terraform:

- **The telemetry service.** The `Dockerfile` at the repository root serves the read-only telemetry tools of each scenario over MCP streamable HTTP. It runs on ECS Fargate behind an Application Load Balancer (ALB).
- **The online-eval monitor.** A scheduled Fargate task samples failed CI runs, triages them, labels the resolved runs and reports regressions. The ledger is in S3. Alerts go to SNS.

The `rootcause monitor` command is not on `main` yet. The monitor task fails until that command is merged.

```mermaid
flowchart LR
  subgraph GitHub
    GHA["deploy.yml<br/>OIDC, no AWS keys"]
    API["GitHub API<br/>failed CI runs"]
  end
  subgraph AWS
    ECR[("ECR<br/>telemetry, monitor")]
    ALB["ALB :80<br/>health check /healthz"] --> SVC["Fargate Spot service<br/>rootcause telemetry-http"]
    SCH["EventBridge Scheduler<br/>daily"] --> MON["Fargate Spot task<br/>monitor-task.sh"]
    MON <--> S3[("S3 ledger<br/>versioned, encrypted, private")]
    MON -- "report exit 1" --> SNS["SNS alerts"]
    EVR["EventBridge rule<br/>task crash"] --> SNS
    BUD["AWS Budgets"] --> SNS
    SM["Secrets Manager<br/>GitHub token"] -.-> MON
    CW[("CloudWatch Logs<br/>14 days")]
  end
  GHA -- "push images" --> ECR
  GHA -- "terraform apply" --> AWS
  ECR -.-> SVC
  ECR -.-> MON
  MON -- "read-only gh calls" --> API
  SVC -.-> CW
  MON -.-> CW
  SNS --> MAIL["Email"]
```

## Files

| File | Contents |
|---|---|
| `versions.tf` | Terraform and AWS provider versions. Partial S3 backend. |
| `network.tf` | Default VPC, security groups. |
| `ecr.tf` | Two ECR repositories with immutable tags and a lifecycle policy. |
| `ecs.tf`, `logs.tf` | Cluster, telemetry service, ALB, log groups. |
| `monitor.tf` | Ledger bucket, SNS topic, monitor task, schedule, crash alert. |
| `iam.tf` | Execution, task and scheduler roles. |
| `github_oidc.tf` | GitHub OIDC provider, plan role, deploy role. |
| `budget.tf` | Monthly cost budget with alerts. |
| `tests/plan.tftest.hcl` | Plan tests against a mocked provider. |
| `Dockerfile.monitor`, `monitor-task.sh` | Monitor image and its entrypoint. |

## Security model

- GitHub Actions gets AWS access through OIDC only. No AWS access key exists.
- The deploy role trusts only jobs in the `production` environment of `OrenSegal/rootcause`. Restrict that environment to the `main` branch.
- The plan role trusts only pull requests of the same repository. It has `ReadOnlyAccess` and write access to the state lock file.
- The deploy role cannot change its own policies or the policies of the plan role. A person applies changes to those two roles locally.
- The telemetry task role has no permissions. The service reads only files in its image.
- The monitor task role can read and write the ledger object, write reports and publish to the alert topic. Nothing else.
- Terraform stores the ARN of the GitHub token secret. It never stores the token.
- The ALB listens on HTTP port 80. Add an ACM certificate and an HTTPS listener before you use a public domain.

## Cost estimate

These are estimates from us-east-1 list prices. Check the AWS pricing pages before you apply.

| Item | Monthly (USD) |
|---|---|
| ALB, fixed hourly charge | about 16.50 |
| Public IPv4 addresses (2 on the ALB, 1 on the service task) | about 11 |
| Fargate Spot, 0.25 vCPU and 0.5 GB, all month | about 3 |
| Monitor task, daily, about 5 minutes | less than 0.10 |
| Secrets Manager, 1 secret | 0.40 |
| CloudWatch Logs, S3, SNS, ECR | less than 1 |
| **Total with the service** | **about 32** |
| **Total with `enable_service = false`** | **about 1.50** |

The budget alarm sends an alert at 80% of `monthly_budget_usd` (actual) and at 100% (forecast). The default budget is 40 USD.

## Bootstrap (one time)

You need an AWS account, the AWS CLI with administrator credentials, Docker and Terraform 1.9 or later.

1. Create the state bucket:

   ```bash
   aws s3api create-bucket --bucket YOUR-tfstate --region us-east-1
   aws s3api put-bucket-versioning --bucket YOUR-tfstate --versioning-configuration Status=Enabled
   aws s3api put-public-access-block --bucket YOUR-tfstate \
     --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
   ```

2. Create a fine-grained GitHub token. Give it read access to Actions, Contents and Pull requests on the monitored repositories only.
3. Put the token in Secrets Manager. Type the value at the prompt. Do not put it in a file or in shell history:

   ```bash
   read -rs GH_TOKEN_VALUE
   aws secretsmanager create-secret --name rootcause/github-token --secret-string "$GH_TOKEN_VALUE"
   unset GH_TOKEN_VALUE
   ```

4. Copy `backend.hcl.example` to `backend.hcl`. Write your bucket name in it.
5. Copy `terraform.tfvars.example` to `terraform.tfvars`. Write the state bucket, the secret ARN and the repositories in it.
6. Initialize Terraform:

   ```bash
   cd deploy/aws
   terraform init -backend-config=backend.hcl
   ```

7. Create the ECR repositories first. The service needs an image before it can start:

   ```bash
   terraform apply -target='aws_ecr_repository.this' -var image_tag=bootstrap
   ```

8. Build and push the two images with the commit sha as the tag:

   ```bash
   TAG=$(git rev-parse HEAD)
   REG=$(aws sts get-caller-identity --query Account --output text).dkr.ecr.us-east-1.amazonaws.com
   aws ecr get-login-password | docker login --username AWS --password-stdin "$REG"
   docker build -t "$REG/rootcause-telemetry:$TAG" ../..
   docker build -f Dockerfile.monitor -t "$REG/rootcause-monitor:$TAG" ../..
   docker push "$REG/rootcause-telemetry:$TAG"
   docker push "$REG/rootcause-monitor:$TAG"
   ```

9. Apply the full stack:

   ```bash
   terraform apply -var image_tag="$TAG"
   ```

10. Open the `telemetry_url` output. Make sure that it returns `"status": "ok"`.
11. Confirm the SNS email subscription, if you set `alert_email`.
12. Activate `project` as a cost allocation tag in the Billing console. The budget filters on this tag.
13. In GitHub, create the `production` environment. Restrict it to the `main` branch.
14. In GitHub, set these repository variables: `AWS_REGION`, `AWS_PLAN_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET`, `GH_TOKEN_SECRET_ARN`, `MONITOR_REPOSITORIES` (a JSON list) and optionally `ALERT_EMAIL`. Get the role ARNs from `terraform output`.

After step 14, each push to `main` that changes the stack, the source or the scenarios builds new images and applies. Each pull request that changes `deploy/` gets a plan in its job summary.

## Checks

The `terraform-check` job in `.github/workflows/deploy.yml` runs these commands. Run them locally before you push:

```bash
cd deploy/aws
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform test
tflint --init && tflint
```

`terraform test` plans the stack against a mocked AWS provider. It needs no AWS account.

## Run the monitor now

The schedule runs the monitor daily at 06:17 UTC. To run it now, start the task by hand:

```bash
aws ecs run-task --cluster rootcause --task-definition rootcause-monitor \
  --capacity-provider-strategy capacityProvider=FARGATE_SPOT,weight=1 \
  --network-configuration "awsvpcConfiguration={subnets=[SUBNET_ID],securityGroups=[SG_ID],assignPublicIp=ENABLED}"
```

## Teardown

1. Empty the ledger bucket. It is versioned, so delete all versions:

   ```bash
   aws s3api delete-objects --bucket "$(terraform output -raw ledger_bucket)" \
     --delete "$(aws s3api list-object-versions --bucket "$(terraform output -raw ledger_bucket)" \
       --query '{Objects: Versions[].{Key:Key,VersionId:VersionId}}' --output json)"
   ```

2. Delete all images in the two ECR repositories.
3. Destroy the stack:

   ```bash
   terraform destroy -var image_tag="$TAG"
   ```

4. Delete the secret and the state bucket by hand, if you do not need them.

The bucket and the ECR repositories have no `force_destroy`. This prevents an accidental `destroy` from deleting the ledger.

## Limitations

- **Not applied.** The plan is tested against a mocked provider only. A real apply can find errors that a mock cannot find, for example IAM permissions that the deploy role does not have.
- **tflint did not run locally.** The `terraform-check` job runs it in CI.
- **HTTP only.** The ALB has no TLS listener.
- **Fargate Spot.** AWS can stop the service task with two minutes of notice. ECS starts a new task. Use `FARGATE` in `ecs.tf` if the service must not stop.
- **One task.** The service has `desired_count = 1`. It has no auto scaling.
- **The default VPC.** The stack uses the default VPC and its public subnets. A production account usually has its own VPC.
