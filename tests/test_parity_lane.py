from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _lane_env() -> tuple[str, ...]:
    """LANE_ENV from tests/parity/conftest.py, read from its source: importing it would run the lane's
    conftest a second time, outside the lane."""
    tree = ast.parse((REPO / "tests" / "parity" / "conftest.py").read_text(encoding="utf-8"))
    (value,) = [
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["LANE_ENV"]
    ]
    return ast.literal_eval(value)


LANE_ENV = _lane_env()


def _pytest(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
        cwd=REPO,
        env={**{k: v for k, v in os.environ.items() if k not in LANE_ENV}, **env},
        capture_output=True,
        text=True,
    )


def test_a_parity_test_that_needs_no_checkout_runs_without_one() -> None:
    run = _pytest({}, "tests/parity/test_port_allowlists.py", "-k", "orders_by_timestamp_examples")
    summary = run.stdout.strip().splitlines()[-1]
    assert run.returncode == 0 and "passed" in summary and "skipped" not in summary, run.stdout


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


def test_parity_sh_requires_exactly_the_lane_env() -> None:
    script = (REPO / "scripts" / "parity.sh").read_text(encoding="utf-8")
    assert sorted(re.findall(r'\[ -z "\$\{(\w+):-\}" \]', script)) == sorted(LANE_ENV)
