# The paste-a-run page on AWS Lambda

**Not yet deployed.** The stack passes `tofu fmt -check` and `tofu validate`. It has not been planned or applied against an AWS account, so nothing here is measured.

An ECR repository, one Lambda container behind a Function URL, a DynamoDB table of request counters and a role limited to its logs, that table and two parameters.

## Before the first apply

1. Configure AWS credentials on the machine that applies.
2. In the AWS console (Systems Manager, Parameter Store) create two `SecureString` parameters:
   - `/rootcause-triage/github-token`: a fine-grained GitHub token with **public repositories, read-only** and no other permission. Visitors choose the repository.
   - `/rootcause-triage/anthropic-api-key` (optional): an API key from a workspace with its own monthly spend limit. Without it the page runs the free rules only and spends nothing on models. A Claude subscription is for your own use and must not answer visitors. AWS itself can still charge, for example for image storage in ECR.

## Deploy

The function needs its image to exist, so the repository is applied first:

```bash
cd terraform
tofu init
tofu apply -target=aws_ecr_repository.this -var image_tag=bootstrap
REPO=$(tofu output -raw ecr_repository_url)
TAG=$(git rev-parse --short HEAD)
cd ..
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin "${REPO%%/*}"
docker build --platform linux/arm64 --provenance=false -f terraform/lambda.Dockerfile -t "$REPO:$TAG" .
docker push "$REPO:$TAG"
cd terraform
tofu apply -var image_tag="$TAG" -var alert_email=you@example.com
tofu output -raw function_url
```

The default deploy is private (`public_url=false`: callers sign requests with SigV4) and runs without a model, so it needs no model key. To open the page to everyone or turn the model on, set `-var public_url=true` or `-var model_per_day=40` together with `-var alert_email=...`; the plan fails without the email.

A new AWS account often has a concurrency quota of 10, and then rejects the reserved concurrency: add `-var reserved_concurrency=-1`. `tofu destroy` removes everything.

## What bounds the bill

| limit | default | where |
|---|---|---|
| runs per address per hour | 10 | `per_ip_hour` |
| runs per day | 300 | `per_day` |
| model answers per day | 0 (model off) | `model_per_day` |
| spend per model answer | $0.05, plus at most one turn | `model_budget_usd` |
| Lambda instances | 2 | `reserved_concurrency` |

**Model spend.** The counters allow 40 x $0.05 = $2 a day, plus at most one turn per answer. The budget prices Haiku at its rate for prompts up to 100K tokens; longer prompts cost five times that and would be undercounted.

**AWS spend is not capped by the counters.** A refused request still runs the function, so a flood bills for as long as instances are busy, up to the concurrency limit: 2 by default, or the whole account quota with `-1`. Set `alert_email`, which warns and does not stop. The model key's workspace limit is the only hard stop here.
