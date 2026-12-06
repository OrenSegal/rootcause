"""The Lambda stack forwards to the port and health path the server really uses, and the
README does not claim a deployment or a measurement that was never made."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_lambda_adapter_targets_the_dockerfile_port_and_a_real_health_route():
    cmd_port = re.search(r'"--port", "(\d+)"', (ROOT / "Dockerfile").read_text())
    tf = (ROOT / "terraform" / "main.tf").read_text()
    lwa_port = re.search(r'AWS_LWA_PORT\s*=\s*"(\d+)"', tf)
    assert cmd_port and lwa_port and cmd_port.group(1) == lwa_port.group(1)
    assert re.search(r'AWS_LWA_READINESS_CHECK_PATH\s*=\s*"/healthz"', tf)
    assert "/opt/extensions/lambda-adapter" in (ROOT / "terraform/lambda.Dockerfile").read_text()


def test_run_on_aws_section_is_marked_undeployed_with_todo_measurements():
    readme = (ROOT / "README.md").read_text()
    section = readme.split("## Run on AWS", 1)[1].split("\n## ", 1)[0]
    assert "not yet deployed" in section.lower()
    for line in section.splitlines():
        if "cold start" in line.lower() or "cost per call" in line.lower():
            assert "TODO" in line, line
