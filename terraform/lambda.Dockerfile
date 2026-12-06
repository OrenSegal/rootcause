# The root Dockerfile's image, plus the AWS Lambda Web Adapter extension, which turns each
# Lambda invocation into an HTTP request to the uvicorn server on port 8000. No app code
# changes: telemetry-http is already stateless with JSON responses. Build the root image
# first (see the README's "Run on AWS"), then this one with --build-arg BASE=<that tag>.
ARG BASE=rootcause-telemetry
FROM ${BASE}
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
