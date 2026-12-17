import importlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from archpin import Tree

SIFTD_SRC = os.environ.get("SIFTD_SRC")
# FROZEN is part of the lane's contract shared with the other libraries; this lane reads only
# source files, so it checks that the path exists and reads nothing from it.
FROZEN = os.environ.get("FROZEN")
SIFTD_COMMIT = "692be278d2240034626509da1e3c05805ce55f8c"
HERE = Path(__file__).parent


def pytest_collection_modifyitems(config, items):
    if SIFTD_SRC and FROZEN:
        return
    skip = pytest.mark.skip(
        reason=f"parity lane: set SIFTD_SRC (a siftd checkout at {SIFTD_COMMIT[:8]}) and FROZEN (the frozen snapshot)"
    )
    for item in items:
        if HERE in Path(str(item.fspath)).parents and "siftd_root" in getattr(item, "fixturenames", ()):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def siftd_root() -> Path:
    assert SIFTD_SRC and FROZEN
    root, frozen = Path(SIFTD_SRC), Path(FROZEN)
    assert (root / "src" / "siftd").is_dir() and (root / "tests" / "architecture").is_dir(), root
    assert frozen.is_dir(), frozen
    head = _git_head(root)
    assert head in (None, SIFTD_COMMIT), (
        f"SIFTD_SRC is at {head[:8]}; the ports target {SIFTD_COMMIT[:8]}: git -C {root} checkout {SIFTD_COMMIT[:8]}"
    )
    return root


def _git_head(root: Path) -> str | None:
    # None for an exported snapshot or a worktree whose .git the sandbox hides: its commit cannot be checked
    try:
        run = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    except OSError:
        return None
    return run.stdout.strip() if run.returncode == 0 else None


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
    sys.dont_write_bytecode = True  # never write bytecode into the siftd checkout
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


@dataclass(frozen=True)
class Append:
    text: str

    def apply(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text() if path.exists() else "") + "\n" + self.text + "\n")


@dataclass(frozen=True)
class Replace:
    old: str
    new: str

    def apply(self, path: Path) -> None:
        text = path.read_text()
        assert text.count(self.old) == 1, f"{path}: {self.old!r} occurs {text.count(self.old)} times"
        path.write_text(text.replace(self.old, self.new))


@pytest.fixture
def planted(siftd_root: Path, tmp_path: Path) -> Callable[[Mapping[str, Append | Replace]], Path]:
    def make(edits: Mapping[str, Append | Replace]) -> Path:
        copy = tmp_path / "siftd"
        if copy.exists():
            shutil.rmtree(copy)
        keep = shutil.ignore_patterns("__pycache__", "static", "*.md", "*.sql", "*.toml", "*.json", "*.js", "*.css")
        shutil.copytree(siftd_root / "src" / "siftd", copy / "src" / "siftd", ignore=keep)
        shutil.copytree(siftd_root / "tests" / "architecture", copy / "tests" / "architecture", ignore=keep)
        for rel, edit in edits.items():
            edit.apply(copy / rel)
        return copy

    return make


@pytest.fixture(scope="session", autouse=True)
def _siftd_imports_see_empty_xdg_dirs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as mp:
        for key in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
            mp.setenv(key, str(tmp_path_factory.mktemp(key)))
        yield
