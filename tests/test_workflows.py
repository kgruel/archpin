"""Workflow pins: CI runs every check `./dev check` runs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"


def _dev_check_commands() -> set[str]:
    """Each tool `./dev check` runs, as `run_uv <tool and subcommand> <paths>` in its scripts."""
    scripts = (REPO / "scripts" / "lint.sh").read_text() + (REPO / "scripts" / "check.sh").read_text()
    return {command.strip() for command in re.findall(r"run_uv ((?:[a-z-]+ )+?)(?:src|tests)/", scripts)}


@pytest.mark.xfail(strict=True, reason="LIB-17: CI does not run ruff format --check")
def test_ci_runs_every_check_dev_check_runs() -> None:
    commands = _dev_check_commands()
    assert {"ty check", "ruff check", "ruff format --check", "pytest"} <= commands, commands
    ci = (WORKFLOWS / "ci.yml").read_text()
    if "./dev check" in ci:
        return
    assert {command for command in commands if command not in ci} == set()
