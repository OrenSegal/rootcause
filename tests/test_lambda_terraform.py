"""The Lambda stack agrees with the code: port, health path, variable names, and a README
that does not claim a deployment that was never made."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TF = (ROOT / "terraform" / "main.tf").read_text()


def test_the_adapter_targets_the_port_and_health_route_the_image_serves():
    dockerfile = (ROOT / "terraform" / "lambda.Dockerfile").read_text()
    cmd_port = re.search(r'"--port", "(\d+)"', dockerfile)
    lwa_port = re.search(r'AWS_LWA_PORT\s*=\s*"(\d+)"', TF)
    assert cmd_port and lwa_port and cmd_port.group(1) == lwa_port.group(1)
    assert re.search(r'AWS_LWA_READINESS_CHECK_PATH\s*=\s*"/healthz"', TF)
    assert "/opt/extensions/lambda-adapter" in dockerfile


def test_every_setting_terraform_passes_is_one_the_app_reads():
    composition = (ROOT / "src/rootcause/composition.py").read_text()
    passed = set(re.findall(r"^\s+ROOTCAUSE_(\w+)\s*=", TF, re.MULTILINE)) - {"QUOTA_TABLE"}
    read = set(re.findall(r'number\("(\w+)"', composition))
    assert passed and passed <= read
    for secret in ("GH_TOKEN", "ANTHROPIC_API_KEY"):
        assert f"{secret}_PARAM" in TF and f'"{secret}"' in composition


def test_the_stack_is_marked_undeployed():
    assert "not yet deployed" in (ROOT / "terraform" / "README.md").read_text().lower()
