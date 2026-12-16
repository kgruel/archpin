"""Workflow pins: CI runs every check `./dev check` runs, and a release publishes only the version its tag names."""

from __future__ import annotations

import os
import re
import subprocess
import textwrap
import tomllib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"


def _dev_check_commands() -> set[str]:
    """Each tool `./dev check` runs, as `run_uv <tool and subcommand> <paths>` in its scripts."""
    scripts = (REPO / "scripts" / "lint.sh").read_text() + (REPO / "scripts" / "check.sh").read_text()
    return {command.strip() for command in re.findall(r"run_uv ((?:[a-z-]+ )+?)(?:src|tests)/", scripts)}


def test_ci_runs_every_check_dev_check_runs() -> None:
    commands = _dev_check_commands()
    assert {"ty check", "ruff check", "ruff format --check", "pytest"} <= commands, commands
    ci = (WORKFLOWS / "ci.yml").read_text()
    if "./dev check" in ci:
        return
    assert {command for command in commands if command not in ci} == set()


GUARD = re.compile(r"- name: Tag names the project version\n\s+run: \|\n((?:(?: {10}.*)?\n)+)")
VERSION = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]


def _guard_passes(ref: str) -> bool:
    """Run publish.yml's guard step as the runner would, on the ref `ref`."""
    found = GUARD.search((WORKFLOWS / "publish.yml").read_text())
    assert found, "publish.yml has no 'Tag names the project version' step"
    script = textwrap.dedent(found.group(1))
    env = {"PATH": os.environ["PATH"], "GITHUB_REF_NAME": ref}
    return (
        subprocess.run(["bash", "-euo", "pipefail", "-c", script], cwd=REPO, env=env, capture_output=True).returncode
        == 0
    )


REFS = st.one_of(
    st.sampled_from(
        [f"v{VERSION}", VERSION, f"v{VERSION}.post1", f"v{VERSION}rc1", "main", "v0.0.0", f"V{VERSION}", ""]
    ),
    st.text(st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"), max_size=12),
)


@pytest.mark.xfail(strict=True, reason="05 §3.1 item 5: publish.yml uploads whatever version the tag builds")
@settings(max_examples=25, deadline=None)
@given(ref=REFS)
def test_publish_runs_only_on_the_tag_that_names_the_project_version(ref: str) -> None:
    """With skip-existing, a tag pushed without a version bump would build the old version and report success."""
    assert _guard_passes(ref) == (ref == f"v{VERSION}")
