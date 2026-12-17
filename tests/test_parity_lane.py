from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _pytest(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
        cwd=REPO,
        env={**{k: v for k, v in os.environ.items() if k not in ("SIFTD_SRC", "FROZEN")}, **env},
        capture_output=True,
        text=True,
    )


def test_a_parity_test_that_needs_no_checkout_runs_without_one() -> None:
    run = _pytest({}, "tests/parity/test_port_allowlists.py", "-k", "orders_by_timestamp_examples")
    summary = run.stdout.strip().splitlines()[-1]
    assert run.returncode == 0 and "passed" in summary and "skipped" not in summary, run.stdout


@pytest.mark.xfail(strict=True, reason="the commit pin runs git rev-parse with check=True")
def test_a_siftd_source_outside_git_still_sets_up(tmp_path: Path) -> None:
    root, frozen = tmp_path / "siftd", tmp_path / "frozen"
    (root / "src" / "siftd").mkdir(parents=True)
    (root / "src" / "siftd" / "__init__.py").write_text("")
    (root / "tests" / "architecture").mkdir(parents=True)
    frozen.mkdir()
    run = _pytest(
        {"SIFTD_SRC": str(root), "FROZEN": str(frozen), "GIT_CEILING_DIRECTORIES": str(tmp_path)},
        "tests/parity/test_port_size.py",
        "--setup-only",
    )
    assert run.returncode == 0, run.stdout
