"""Manifests and pins that must agree. Each of these drifted once (audit A3-03/04/05)."""

import json
import re
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SETUP_UV = re.compile(r"astral-sh/setup-uv@([0-9a-f]{40})")


def _text(rel: str) -> str:
    return (ROOT / rel).read_text()


def _files(*globs: str) -> list[Path]:
    return sorted(p for g in globs for p in ROOT.glob(g))


def test_gemini_extension_version_matches_pyproject():
    py = tomllib.loads(_text("pyproject.toml"))["project"]["version"]
    assert json.loads(_text("gemini-extension.json"))["version"] == py


def test_every_json_manifest_with_a_version_matches_pyproject():
    py = tomllib.loads(_text("pyproject.toml"))["project"]["version"]
    for path in _files("*.json", "marketplace/**/*.json", ".claude-plugin/*.json"):
        data = json.loads(path.read_text())
        if isinstance(data, dict) and "version" in data and "name" in data:
            assert data["version"] == py, path


def test_uv_pin_has_one_source_and_all_copies_agree():
    pin = _text(".tool-versions").split()
    assert pin[0] == "uv"
    version = pin[1]
    major, minor, _ = version.split(".")
    # uv_build floor and ceiling track the pinned uv.
    assert f"uv_build>={version},<{major}.{int(minor) + 1}.0" in _text("pyproject.toml")
    for path in _files(".github/workflows/*.yml"):
        assert not re.search(r'^\s*version: "\d', path.read_text(), re.M), path
    literal = re.compile(r'version: "(\d+\.\d+\.\d+)"|astral-sh/uv:(\d+\.\d+\.\d+)')
    for path in _files("action.yml", "*/action.yml", "marketplace/*/action.yml") + _files(
        "Dockerfile", "terraform/lambda.Dockerfile"
    ):
        for m in literal.finditer(path.read_text()):
            assert (m.group(1) or m.group(2)) == version, path


def test_setup_uv_uses_one_sha_everywhere():
    shas: dict[str, set[Path]] = {}
    for path in _files(
        ".github/workflows/*.yml", "action.yml", "*/action.yml", "marketplace/*/action.yml"
    ):
        for sha in SETUP_UV.findall(path.read_text()):
            shas.setdefault(sha, set()).add(path)
    assert len(shas) == 1, shas


def test_monitor_workflow_is_least_privilege():
    wf = yaml.safe_load(_text(".github/workflows/monitor.yml"))
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["monitor"]["permissions"]["contents"] == "write"
    checkout = wf["jobs"]["monitor"]["steps"][0]
    assert checkout["with"]["persist-credentials"] is False


def test_publish_waits_for_tests_and_dependabot_covers_ecosystems():
    jobs = yaml.safe_load(_text(".github/workflows/release.yml"))["jobs"]
    assert jobs["build"]["needs"] == "test"
    assert jobs["publish"]["needs"] == "build"
    eco = {
        u["package-ecosystem"] for u in yaml.safe_load(_text(".github/dependabot.yml"))["updates"]
    }
    assert {"github-actions", "uv", "docker", "terraform"} <= eco


def test_ecr_images_are_immutable():
    assert 'image_tag_mutability = "IMMUTABLE"' in _text("terraform/main.tf")
