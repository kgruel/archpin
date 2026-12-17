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


@pytest.mark.xfail(strict=True, reason="the lane skips every item under tests/parity, checkout or not")
def test_a_parity_test_that_needs_no_checkout_runs_without_one() -> None:
    run = _pytest({}, "tests/parity/test_port_allowlists.py", "-k", "orders_by_timestamp_examples")
    summary = run.stdout.strip().splitlines()[-1]
    assert run.returncode == 0 and "passed" in summary and "skipped" not in summary, run.stdout
