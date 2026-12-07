"""The parity lane: siftd's own architecture tests against their ports onto ratchets.

Opt-in. Every test here is skipped unless SIFTD_SRC (a siftd checkout) and FROZEN (the frozen
snapshot) are set. FROZEN is part of the lane's contract shared with the other libraries; this
lane reads only source files, so it checks that the path exists and reads nothing from it.

siftd itself is never imported. Its `tests/architecture` helpers are stdlib-only, so the lane
imports them straight from the checkout (or from a planted scratch copy), with bytecode writing
off so the checkout is never touched.
"""

import importlib
import os
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest

from ratchets import Tree

SIFTD_SRC = os.environ.get("SIFTD_SRC")
FROZEN = os.environ.get("FROZEN")
HERE = Path(__file__).parent


def pytest_collection_modifyitems(config, items):
    if SIFTD_SRC and FROZEN:
        return
    skip = pytest.mark.skip(reason="parity lane: set SIFTD_SRC (a siftd checkout) and FROZEN (the frozen snapshot)")
    for item in items:
        if HERE in Path(str(item.fspath)).parents:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def siftd_root() -> Path:
    assert SIFTD_SRC and FROZEN
    root, frozen = Path(SIFTD_SRC), Path(FROZEN)
    assert (root / "src" / "siftd").is_dir() and (root / "tests" / "architecture").is_dir(), root
    assert frozen.is_dir(), frozen
    return root


def load_tree(root: Path) -> Tree:
    return Tree.load(root / "src" / "siftd", repo=root)


@pytest.fixture(scope="session")
def tree(siftd_root: Path) -> Tree:
    return load_tree(siftd_root)


@contextmanager
def _architecture_on_path(root: Path) -> Iterator[Callable[[str], ModuleType]]:
    saved_modules = {k: v for k, v in sys.modules.items() if k == "architecture" or k.startswith("architecture.")}
    for name in saved_modules:
        del sys.modules[name]
    saved_path, saved_bytecode = list(sys.path), sys.dont_write_bytecode
    sys.path.insert(0, str(root / "tests"))
    sys.dont_write_bytecode = True
    try:
        yield lambda name: importlib.import_module(f"architecture.{name}")
    finally:
        for name in [k for k in sys.modules if k == "architecture" or k.startswith("architecture.")]:
            del sys.modules[name]
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path
        sys.dont_write_bytecode = saved_bytecode


def originals(root: Path, *names: str) -> dict[str, ModuleType]:
    """siftd's architecture modules, imported fresh from `root` (each copy has its own parse cache)."""
    with _architecture_on_path(root) as load:
        return {name: load(name) for name in names}


@pytest.fixture
def planted(siftd_root: Path, tmp_path: Path) -> Callable[..., Path]:
    """A scratch copy of siftd's sources and architecture tests, with edits applied.

    `planted({"src/siftd/x.py": ("old", "new")})` replaces text exactly once; a plain string value
    is appended (creating the file when it does not exist).
    """

    def make(edits: dict[str, str | tuple[str, str]]) -> Path:
        copy = tmp_path / "siftd"
        if copy.exists():
            shutil.rmtree(copy)
        keep = shutil.ignore_patterns("__pycache__", "static", "*.md", "*.sql", "*.toml", "*.json", "*.js", "*.css")
        shutil.copytree(siftd_root / "src" / "siftd", copy / "src" / "siftd", ignore=keep)
        shutil.copytree(siftd_root / "tests" / "architecture", copy / "tests" / "architecture", ignore=keep)
        for rel, edit in edits.items():
            path = copy / rel
            if isinstance(edit, tuple):
                old, new = edit
                text = path.read_text()
                assert text.count(old) == 1, f"{rel}: {old!r} occurs {text.count(old)} times"
                path.write_text(text.replace(old, new))
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text((path.read_text() if path.exists() else "") + "\n" + edit + "\n")
        return copy

    return make


@pytest.fixture(scope="session", autouse=True)
def _isolated_xdg(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Insurance: nothing here imports siftd, but if anything ever did it would see empty XDG dirs."""
    base = tmp_path_factory.mktemp("xdg")
    keys = ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")
    saved = {k: os.environ.get(k) for k in keys}
    for key in keys:
        (base / key).mkdir()
        os.environ[key] = str(base / key)
    yield
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
