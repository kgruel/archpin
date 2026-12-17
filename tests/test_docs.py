from __future__ import annotations

import ast
import io
import os
import pkgutil
import re
import subprocess
import textwrap
import tokenize
from collections import Counter
from functools import reduce
from pathlib import Path

import pytest

import archpin
from archpin import Allow, Exempt

REPO = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^( *)```python([^\n]*)\n(.*?)^\1```$", re.M | re.S)
HEADING = re.compile(r"^#{3,4} `([A-Za-z_][\w.]*)`$", re.M)

NOT_RUNNABLE = Allow(
    pin=1,
    entries={
        "README.md:from pathlib import Path": Exempt("the Quickstart loads a src/app checkout found from __file__"),
    },
)


def _fences(name: str) -> list[tuple[int, bool, str]]:
    text = (REPO / name).read_text(encoding="utf-8")
    return [
        (text.count("\n", 0, m.start()) + 2, m.group(2).strip() == "runnable", textwrap.dedent(m.group(3)))
        for m in FENCE.finditer(text)
    ]


DOCS = ("README.md", "docs/guide.md")
SAMPLES = [(name, line, code) for name in DOCS for line, runnable, code in _fences(name) if runnable]


def test_every_python_fence_runs_or_says_why_not() -> None:
    unmarked = Counter(
        f"{name}:{code.splitlines()[0]}" for name in DOCS for _, runnable, code in _fences(name) if not runnable
    )
    NOT_RUNNABLE.check(unmarked, rule="doc fences run", fix="mark the fence `python runnable` and make it run").check()
    guide = [line for name, line, _ in SAMPLES if name == "docs/guide.md"]
    assert guide, "docs/guide.md has no runnable sample: the fence pattern no longer matches"


@pytest.mark.parametrize(("name", "line", "code"), SAMPLES, ids=[f"{name}:{line}" for name, line, _ in SAMPLES])
def test_a_runnable_doc_sample_runs(
    name: str, line: int, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    exec(compile(code, f"{name}:{line}", "exec"), {"__name__": f"doc_sample_{line}"})


def test_api_md_documents_exactly_the_public_surface() -> None:
    headings = HEADING.findall((REPO / "docs" / "api.md").read_text(encoding="utf-8"))
    documented, public = {heading for heading in headings if "." not in heading}, set(archpin.__all__)
    assert documented == public, f"no heading: {sorted(public - documented)}; not public: {sorted(documented - public)}"
    for heading in headings:
        root, *members = heading.split(".")
        assert root in documented, f"{heading} has no {root} heading of its own"
        assert not [m for m in members if m.startswith("_")], f"{heading} documents a private member"
        reduce(getattr, members, getattr(archpin, root))
    assert [m.name for m in pkgutil.iter_modules(archpin.__path__) if not m.name.startswith("_")] == []


LOCAL_PATH = re.compile(r"/home/|/Users/|/scratchpad\b")


def _markdown_files(root: Path) -> list[str]:
    git = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.md"]
    listed = subprocess.run(git, cwd=root, capture_output=True)
    if listed.returncode == 0:
        names = [os.fsdecode(name) for name in listed.stdout.split(b"\0") if name]
    else:
        names = [p.relative_to(root).as_posix() for p in root.rglob("*.md")]
        names = [name for name in names if not any(part.startswith(".") for part in name.split("/"))]
    return sorted(name for name in names if (root / name).is_file())


def test_markdown_files_outside_a_git_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    for name in ("README.md", "docs/caf\u00e9.md", ".venv/lib/vendored.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("text\n", encoding="utf-8")
    assert _markdown_files(tmp_path) == ["README.md", "docs/caf\u00e9.md"]


def test_markdown_files_names_a_non_ascii_path_as_it_is(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in ("README.md", "docs/caf\u00e9.md", "ignored.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("text\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("ignored.md\n", encoding="utf-8")
    assert _markdown_files(tmp_path) == ["README.md", "docs/caf\u00e9.md"]


def test_no_markdown_file_names_a_local_path() -> None:
    names = _markdown_files(REPO)
    assert "README.md" in names, "no README.md listed: the check would pass on nothing"
    found = Counter(
        f"{name}:{n}"
        for name in names
        for n, line in enumerate((REPO / name).read_text(encoding="utf-8").splitlines(), 1)
        if LOCAL_PATH.search(line)
    )
    Allow().check(found, rule="docs name no local path", fix="cite a repo-relative path, or describe it").check()


OTHER_PROJECTS = re.compile(
    r"(?<![A-Za-z0-9])(?:siftd|stream[-_ ]?archiver|strange[-_ ]?loops|loops|painted|rex[-_ ]?desk|millwork|atlas"
    r"|faceplate|ftsvec|harnesslog|platmap|rawcask|derived[-_ ]?cache|jarlift)(?![A-Za-z0-9])",
    re.I,
)
NAMES_OTHER_PROJECT = Allow(pin=0, entries={})


def _py_comments(source: str) -> dict[int, str]:
    return {
        t.start[0]: t.string
        for t in tokenize.generate_tokens(io.StringIO(source).readline)
        if t.type == tokenize.COMMENT
    }


def _doc_texts() -> dict[str, str]:
    skip = ("tests/", "scripts/")
    texts: dict[str, str] = {}
    for name in _markdown_files(REPO):
        if name.startswith(skip):
            continue
        for n, line in enumerate((REPO / name).read_text(encoding="utf-8").splitlines(), 1):
            texts[f"{name}:{n}"] = line
    for path in sorted((REPO / "examples").rglob("*")):
        if "__pycache__" not in path.parts:
            texts[f"{path.relative_to(REPO).as_posix()}:name"] = path.name
    for path in sorted([*(REPO / "src").rglob("*.py"), *(REPO / "examples").rglob("*.py")]):
        if "__pycache__" in path.parts:
            continue
        rel, source = path.relative_to(REPO).as_posix(), path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    texts[f"{rel}:{getattr(node, 'lineno', 1)}"] = doc
        for n, comment in _py_comments(source).items():
            texts[f"{rel}:{n}"] = comment
    return texts


def test_docs_name_no_other_project() -> None:
    texts = _doc_texts()
    assert "README.md:1" in texts, "no Markdown scanned"
    for root in ("src/", "examples/"):
        assert any(k.startswith(root) for k in texts), f"nothing scanned under {root}"
    found = Counter(key for key, text in texts.items() if OTHER_PROJECTS.search(text))
    NAMES_OTHER_PROJECT.check(
        found, rule="docs name no other project", fix="state archpin's own behaviour; move the composition elsewhere"
    ).check()


@pytest.mark.xfail(strict=True, reason="a comment on a docstring's key line replaces the docstring")
def test_a_comment_sharing_a_line_with_a_docstring_hides_neither(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(globals(), "REPO", tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "module.py").write_text('#!/usr/bin/env python\n"""Ported from siftd."""\n')
    (tmp_path / "src" / "header.py").write_text('def load():  # helper\n    """Ported from siftd."""\n')
    texts = _doc_texts()
    assert {key for key, text in texts.items() if OTHER_PROJECTS.search(text)} == {"src/module.py:1", "src/header.py:1"}
