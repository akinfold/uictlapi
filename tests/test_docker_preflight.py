"""Check Docker preflight failures without requiring a Docker daemon."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check-docker.sh"
pytestmark = pytest.mark.skipif(
    not SCRIPT.is_file(),
    reason="Docker preflight is not included in this distribution.",
)


@pytest.fixture
def preflight(tmp_path):
    commands_path = tmp_path / "commands.jsonl"
    docker = tmp_path / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        + """
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
with Path(os.environ["DOCKER_COMMANDS"]).open("a") as commands:
    commands.write(json.dumps(args) + "\\n")
failure = os.environ.get("DOCKER_FAILURE")
if args[:2] == ["buildx", "build"]:
    if failure == "build" and "linux/arm64" in args:
        sys.exit(19)
if args[:2] == ["image", "inspect"]:
    architecture = args[-1].rsplit(":", 1)[-1]
    if failure == "platform":
        architecture = "wrong"
    print("linux/" + architecture)
if args[:1] == ["run"] and failure == "smoke":
    sys.exit(19)
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)

    def run(failure=""):
        env = os.environ | {
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "DOCKER_COMMANDS": str(commands_path),
            "DOCKER_FAILURE": failure,
        }
        result = subprocess.run(
            ["bash", str(SCRIPT)], env=env, text=True, capture_output=True
        )
        commands = [
            json.loads(line)
            for line in commands_path.read_text(encoding="utf-8").splitlines()
        ]
        return result, commands

    return run


def test_preflight_builds_both_platforms_and_smokes_only_amd64(preflight):
    result, commands = preflight()
    assert result.returncode == 0, result.stderr
    builds = [args for args in commands if args[:2] == ["buildx", "build"]]
    assert len(builds) == 2
    assert {args[args.index("--platform") + 1] for args in builds} == {
        "linux/amd64",
        "linux/arm64",
    }
    for args in builds:
        assert "--load" in args
        assert "--no-cache" in args
        assert "--pull" in args
        assert args[args.index("--builder") + 1] == "default"
    runs = [args for args in commands if args[0] == "run"]
    assert len(runs) == 3
    for args in runs:
        assert args[args.index("--platform") + 1] == "linux/amd64"
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--name") + 1].startswith("uictlapi-check-")
    assert runs[0][-1] == "--help"
    assert runs[1][-1] == "--version"
    assert "--entrypoint" in runs[2]
    assert not any("--push" in args or "login" in args for args in commands)
    assert commands[-2][:3] == ["container", "rm", "--force"]
    assert commands[-1][:3] == ["image", "rm", "--force"]


@pytest.mark.parametrize("failure", ["build", "platform", "smoke"])
def test_preflight_rejects_failures_and_cleans_up(preflight, failure):
    result, commands = preflight(failure)
    assert result.returncode != 0
    assert commands[-2][:3] == ["container", "rm", "--force"]
    assert commands[-1][:3] == ["image", "rm", "--force"]
    if failure != "smoke":
        assert not any(args[0] == "run" for args in commands)


def test_runtime_needs_no_emulation_or_compiler():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    build, runtime = dockerfile.split("FROM python:3.11-slim AS runtime", 1)
    assert "FROM --platform=$BUILDPLATFORM" in build
    assert "--only-binary=:all:" in build
    assert "ARG TARGETARCH" in build
    assert not any(line.startswith("RUN ") for line in runtime.splitlines())
    assert "gcc" not in dockerfile
    assert "USER app" in runtime
    assert 'ENTRYPOINT ["uictlapi"]' in runtime
