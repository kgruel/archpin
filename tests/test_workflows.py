from __future__ import annotations

import os
import re
import subprocess
import textwrap
import tomllib
from pathlib import Path

from hypothesis import example, given, settings
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"


RUN_UV_WORDS_BEFORE_FIRST_PATH_OR_VALUE = re.compile(r"run_uv((?: -{0,2}[A-Za-z][\w-]*(?=\s|$))+)")


def _dev_check_commands() -> set[str]:
    scripts = (REPO / "scripts" / "lint.sh").read_text() + (REPO / "scripts" / "check.sh").read_text()
    return {" ".join(words.split()) for words in RUN_UV_WORDS_BEFORE_FIRST_PATH_OR_VALUE.findall(scripts)}


def _run_lines(workflow: str) -> list[str]:
    lines: list[str] = []
    run_block_key_indent: int | None = None
    for line in workflow.splitlines():
        indent, text = len(line) - len(line.lstrip()), line.strip()
        if run_block_key_indent is not None and (not text or indent > run_block_key_indent):
            if text and not text.startswith("#"):
                lines.append(text)
            continue
        run_block_key_indent = None
        if text.startswith("#"):
            continue
        if run := re.match(r"(?:- )?run:\s*(.*)$", text):
            if run.group(1) in {"|", "|-", ">", ">-"}:
                run_block_key_indent = indent
            else:
                lines.append(run.group(1))
    return lines


def test_ci_runs_every_check_dev_check_runs() -> None:
    commands = _dev_check_commands()
    assert {"ty check", "ruff check", "ruff format --check", "pytest"} <= commands, commands
    runs = _run_lines((WORKFLOWS / "ci.yml").read_text())
    if any(run.startswith("./dev check") for run in runs):
        return
    assert {command for command in commands if not any(command in run for run in runs)} == set(), runs


GUARD = re.compile(r"- name: Tag names the project version\n\s+run: \|\n((?:(?: {10}.*)?\n)+)")
VERSION = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]


def _guard_passes(ref_type: str, name: str) -> bool:
    found = GUARD.search((WORKFLOWS / "publish.yml").read_text())
    assert found, "publish.yml has no 'Tag names the project version' step"
    script = textwrap.dedent(found.group(1))
    full = f"refs/{'tags' if ref_type == 'tag' else 'heads'}/{name}"
    env = {"PATH": os.environ["PATH"], "GITHUB_REF": full, "GITHUB_REF_TYPE": ref_type, "GITHUB_REF_NAME": name}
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


@settings(max_examples=25, deadline=None)
@given(ref_type=st.sampled_from(["tag", "branch"]), name=REFS)
@example(ref_type="branch", name=f"v{VERSION}")
def test_publish_runs_only_on_the_tag_that_names_the_project_version(ref_type: str, name: str) -> None:
    assert _guard_passes(ref_type, name) == (ref_type == "tag" and name == f"v{VERSION}")


def _steps(workflow: str) -> list[str]:
    return re.split(r"\n(?=      - )", workflow)[1:]


def test_the_guard_runs_before_anything_is_built_or_published() -> None:
    steps = _steps((WORKFLOWS / "publish.yml").read_text())
    (guard,) = [i for i, step in enumerate(steps) if "- name: Tag names the project version" in step]
    acting = [i for i, step in enumerate(steps) if "uv build" in step or "gh-action-pypi-publish" in step]
    assert len(acting) == 2, "publish.yml no longer has one build step and one publish step: update this test"
    assert guard < min(acting), "the guard step must run before the build and publish steps"
    assert not re.search(r"^ +(if|continue-on-error):", steps[guard], re.M), "the guard step must not be skippable"
