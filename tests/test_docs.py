"""Docs pins: guide samples run, docs/api.md matches the public surface, and Markdown names no local path."""

from __future__ import annotations

import pkgutil
import re
import subprocess
import textwrap
from collections import Counter
from functools import reduce
from pathlib import Path

import pytest

import archpin
from archpin import Allow, Exempt

REPO = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^( *)```python([^\n]*)\n(.*?)^\1```$", re.M | re.S)
HEADING = re.compile(r"^#{3,4} `([A-Za-z_][\w.]*)`$", re.M)

# Python fences that are not marked `python runnable`, keyed `file:first code line`. Shrink-only.
NOT_RUNNABLE = Allow(
    pin=1,
    entries={
        "README.md:from pathlib import Path": Exempt("the Quickstart loads a src/app checkout found from __file__"),
    },
)


def _fences(name: str) -> list[tuple[int, bool, str]]:
    """(line of the first code line, marked runnable, dedented code) for every python fence in `name`."""
    text = (REPO / name).read_text(encoding="utf-8")
    return [
        (text.count("\n", 0, m.start()) + 2, m.group(2).strip() == "runnable", textwrap.dedent(m.group(3)))
        for m in FENCE.finditer(text)
    ]


SAMPLES = [(line, code) for line, runnable, code in _fences("docs/guide.md") if runnable]


def test_every_python_fence_runs_or_says_why_not() -> None:
    unmarked = Counter(
        f"{name}:{code.splitlines()[0]}"
        for name in ("README.md", "docs/guide.md")
        for _, runnable, code in _fences(name)
        if not runnable
    )
    NOT_RUNNABLE.check(unmarked, rule="doc fences run", fix="mark the fence `python runnable` and make it run").check()
    assert SAMPLES, "docs/guide.md has no runnable sample: the fence pattern no longer matches"


@pytest.mark.parametrize(("line", "code"), SAMPLES, ids=[f"guide.md:{line}" for line, _ in SAMPLES])
def test_a_runnable_guide_sample_runs(line: int, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    exec(compile(code, f"docs/guide.md:{line}", "exec"), {"__name__": f"guide_sample_{line}"})


def test_api_md_documents_exactly_the_public_surface() -> None:
    headings = HEADING.findall((REPO / "docs" / "api.md").read_text(encoding="utf-8"))
    documented, public = {heading.split(".")[0] for heading in headings}, set(archpin.__all__)
    assert documented == public, f"no heading: {sorted(public - documented)}; not public: {sorted(documented - public)}"
    for heading in headings:  # a member heading (`Tree.load`) names something that exists
        root, *members = heading.split(".")
        reduce(getattr, members, getattr(archpin, root))
    assert [m.name for m in pkgutil.iter_modules(archpin.__path__) if not m.name.startswith("_")] == []


LOCAL_PATH = re.compile(r"/home/|/Users/|/scratchpad\b")


def test_no_markdown_file_names_a_local_path() -> None:
    git = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"]
    names = subprocess.run(git, cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    assert "README.md" in names, "git lists no README.md: the check would pass on nothing"
    found = Counter(
        f"{name}:{n}"
        for name in names
        for n, line in enumerate((REPO / name).read_text(encoding="utf-8").splitlines(), 1)
        if LOCAL_PATH.search(line)
    )
    Allow().check(found, rule="docs name no local path", fix="cite a repo-relative path, or describe it").check()
