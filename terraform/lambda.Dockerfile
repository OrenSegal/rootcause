# The paste-a-run page as a Lambda container image. Build from the repository root:
#   docker build --platform linux/arm64 --provenance=false -f terraform/lambda.Dockerfile .
# The AWS Lambda Web Adapter turns each invocation into an HTTP request to uvicorn.
FROM scratch AS gh-amd64
ADD --checksum=sha256:1bbab1a7006c882dcfb729ea48dd592958b0a681b38da26692018f941955266d \
    https://github.com/cli/cli/releases/download/v2.106.1/gh_2.106.1_linux_amd64.tar.gz /gh.tar.gz
FROM scratch AS gh-arm64
ADD --checksum=sha256:b661012cb007e5bb27ddc95946c1a4280d266f93af0c99cae7623b7480b72024 \
    https://github.com/cli/cli/releases/download/v2.106.1/gh_2.106.1_linux_arm64.tar.gz /gh.tar.gz
FROM gh-${TARGETARCH} AS gh

# TODO(A3-06): pin by digest (python:3.14-slim@sha256:...) once resolvable; Dependabot (docker) bumps the tag.
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
COPY --from=gh /gh.tar.gz /tmp/gh.tar.gz
RUN tar -xzf /tmp/gh.tar.gz -C /usr/local --strip-components=1 && rm /tmp/gh.tar.gz

# Lambda's filesystem is read-only except /tmp, and gh writes its config under HOME.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --extra aws --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --extra aws

ENV HOME=/tmp GH_NO_UPDATE_NOTIFIER=1
USER nobody
EXPOSE 8000
CMD ["/app/.venv/bin/rootcause", "web", "--host", "0.0.0.0", "--port", "8000"]
