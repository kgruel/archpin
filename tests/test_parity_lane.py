from __future__ import annotations

import ast
import os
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


def _parity_sh(tmp_path: Path, lane: dict[str, str]) -> tuple[int, bool]:
    """Run scripts/parity.sh with ``lane`` as the only lane variables set and a stub uv: its exit code,
    and whether it reached uv."""
    stub = tmp_path / "bin" / "uv"
    stub.parent.mkdir(exist_ok=True)
    ran = tmp_path / "ran"
    ran.unlink(missing_ok=True)
    stub.write_text(f"#!/usr/bin/env bash\ntouch {ran}\n", encoding="utf-8")
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in LANE_ENV}
    env["PATH"] = f"{stub.parent}{os.pathsep}{env['PATH']}"
    done = subprocess.run(["bash", str(REPO / "scripts" / "parity.sh")], env={**env, **lane}, capture_output=True)
    return done.returncode, ran.exists()


def test_parity_sh_runs_the_lane_only_with_every_lane_variable_set(tmp_path: Path) -> None:
    every = {name: str(tmp_path) for name in LANE_ENV}
    assert _parity_sh(tmp_path, every) == (0, True)
    for name in LANE_ENV:
        for lane in ({k: v for k, v in every.items() if k != name}, {**every, name: ""}):
            code, ran = _parity_sh(tmp_path, lane)
            assert code != 0 and not ran, f"parity.sh ran the lane with {name}={lane.get(name)!r}"
