"""The layered-package example (examples/layered_package), exercised two ways.

Always: on a small planted tree of that shape, where every rule is clean and each planted
violation is caught by exactly the rule that owns it. With TEXTKIT_REPO set to a checkout of the
package the rules were ported from: on the real tree, and against that package's own test code run
over the same tree and over planted copies (read, never imported, never modified).
"""

import ast
import importlib.machinery
import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

from archpin import Tree

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "layered_package" / "layered_architecture.py"


def _load_example(package: str = "textkit"):
    """The example module, with its package name swapped for `package` when it is not `textkit`."""
    name = f"layered_architecture_{package}"
    source = EXAMPLE.read_text(encoding="utf-8").replace("textkit", package)
    module = importlib.util.module_from_spec(importlib.machinery.ModuleSpec(name, None))
    sys.modules[name] = module
    exec(compile(source, str(EXAMPLE), "exec"), module.__dict__)
    return module


ex = _load_example()
RULE_NAMES = [
    "layer core",
    "layer views",
    "layer cli",
    "layer tui",
    "flag-free",
    "runtime deps",
    "private symbols",
    "frozen dataclasses",
    "raise sites",
    "block rows",
    "len guardrail",
]
RULES = dict(zip(RULE_NAMES, ex.RULES, strict=True))

FACADE = "from importlib import import_module as _import_module\n"
GETATTR = "import importlib\ndef __getattr__(name):\n    return importlib.import_module(_LAZY[name], __name__)\n"
TEXT_INPUT = (
    "from dataclasses import dataclass\n@dataclass(frozen=True)\nclass TextInputState:\n"
    "    text: str = ''\n"
    "    def insert(self, ch): return len(ch)\n"
    "    def delete_forward(self): return len(self.text)\n"
    "    def move_right(self): return len(self.text)\n"
    "    def move_end(self): return len(self.text)\n"
    "    def set_text(self, text): return len(text)\n"
    "    def _ensure_visible(self, text): return len(text) + len(text) + len(text)\n"
)
MINI_TREE = {
    "textkit/__init__.py": FACADE + "from ._color import _blend\n",
    "textkit/__main__.py": "import importlib.util\ndef _tour_dispatch(p):\n    importlib.util.spec_from_file_location('t', p)\n",
    "textkit/_demo_cli.py": "import importlib.util\ndef run_demo(p):\n    importlib.util.spec_from_file_location('d', p)\n",
    "textkit/_color.py": "def _blend(): pass\n",
    "textkit/_timer.py": "from dataclasses import dataclass\n@dataclass\nclass FrameRecord:\n    n: int = 0\n",
    "textkit/_doc_pages.py": "def serve():\n    raise RuntimeError('could not start server')\n",
    "textkit/vocabulary.py": "import re\n",
    "textkit/refs.py": "from .vocabulary import re\n",
    "textkit/core/__init__.py": FACADE,
    "textkit/core/block.py": (
        "import wcwidth\nclass Block:\n    def __init__(self, rows): self._rows = rows\n"
        "def _take_runs_prefix(text): return len(text), len(text)\ndef _rest_runs(text): return len(text)\n"
    ),
    "textkit/core/compose.py": "from .block import Block\n",
    "textkit/views/__init__.py": GETATTR,
    "textkit/views/lens/__init__.py": GETATTR,
    "textkit/views/lens/shape.py": "from ...core import block\n",
    "textkit/views/components/__init__.py": "",
    "textkit/views/components/_text_input.py": TEXT_INPUT,
    "textkit/views/components/_data_explorer.py": "def size(rows): return len(rows)\n",
    "textkit/cli/__init__.py": FACADE,
    "textkit/cli/runner.py": "from dataclasses import dataclass\n@dataclass\nclass CliRunner:\n    cache: dict\n",
    "textkit/cli/complete.py": "def _tolerant_split(): pass\n",
    "textkit/cli/completion_shell.py": "from .complete import _tolerant_split\n",
    "textkit/cli/stream_surface.py": "from ..tui.surface import Surface\n",
    "textkit/cli/live_meter.py": "def dress():\n    from ..views import cost_meter\n",
    "textkit/tui/__init__.py": "",
    "textkit/tui/surface.py": "from ..core.block import Block\nclass Surface: pass\n",
}

# rule -> (file, line appended to it) that only that rule may object to.
PLANTS = {
    "layer core": ("textkit/core/compose.py", "from textkit.views import lens"),
    "layer views": ("textkit/views/lens/shape.py", "from ...cli import runner"),
    "layer cli": ("textkit/cli/runner.py", "from ..tui.surface import Surface"),
    "layer tui": ("textkit/tui/surface.py", "if TYPE_CHECKING:\n    from textkit.cli import runner"),
    "flag-free": ("textkit/vocabulary.py", "import argparse"),
    "runtime deps": ("textkit/tui/surface.py", "def lazy():\n    import requests"),
    "private symbols": ("textkit/cli/runner.py", "from textkit._timer import _clock"),
    "frozen dataclasses": ("textkit/views/lens/shape.py", "@dataclass(frozen=False)\nclass Mutable: pass"),
    "raise sites": ("textkit/core/compose.py", "def bad():\n    raise ValueError('x')"),
    "block rows": ("textkit/views/lens/shape.py", "def peek(b): return b._rows"),
    "len guardrail": ("textkit/core/compose.py", "def width(title): return len(title)"),
}


def test_every_rule_is_clean_on_a_tree_of_textkit_shape():
    tree = Tree.from_sources(MINI_TREE)
    for name, rule in RULES.items():
        assert rule(tree).findings == (), f"{name}:\n{rule(tree).render()}"


@pytest.mark.parametrize("planted", sorted(PLANTS))
def test_each_planted_violation_is_caught_by_its_rule_alone(planted):
    path, line = PLANTS[planted]
    tree = Tree.from_sources({**MINI_TREE, path: MINI_TREE[path] + line + "\n"})
    failing = {name for name, rule in RULES.items() if rule(tree).findings}
    assert failing == {planted}


def test_an_unresolvable_relative_import_is_reported_not_raised():
    runner = MINI_TREE["textkit/cli/runner.py"] + "from .... import _x\n"
    report = ex.private_symbols(Tree.from_sources({**MINI_TREE, "textkit/cli/runner.py": runner}))
    assert report.keys() == {"textkit.cli.runner -> ...."}


def test_the_example_runs_as_a_script(tmp_path, capsys):
    for path, source in MINI_TREE.items():
        (tmp_path / "src" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "src" / path).write_text(source)
    assert ex.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out.count(": clean") == len(RULES)


# --- Against a real painted checkout (opt-in) ----------------------------------------------------
PAINTED_REPO = os.environ.get("PAINTED_REPO")
real_ex = _load_example("painted")
real_rules = dict(zip(RULE_NAMES, real_ex.RULES, strict=True))
real = pytest.mark.skipif(not PAINTED_REPO, reason="set PAINTED_REPO to a painted checkout")

HELPERS = ("_module_name_for_file", "_resolve_relative_module", "_iter_imported_modules", "_assert_no_imports")


def painted_originals(root: Path) -> dict:
    """painted's own test code, executed against `root` without importing painted.

    `test_architecture_invariants.py` imports only the stdlib and pytest at module level, plus four
    AST helpers from `tests/helpers.py`, whose module-level import of painted is the one thing
    skipped: those four functions are compiled alone. `__file__` points into `root`, which is
    where both files derive the tree they read.
    """
    repo = Path(PAINTED_REPO or "")
    helpers = ast.parse((repo / "tests" / "helpers.py").read_text())
    namespace: dict = {
        "__file__": str(root / "tests" / "unit" / "test_architecture_invariants.py"),
        "__name__": "painted_original",
        "PAINTED_SRC": root / "src",
        "ast": ast,
        "Path": Path,
    }
    keep = [n for n in helpers.body if isinstance(n, ast.FunctionDef) and n.name in HELPERS]
    exec(compile(ast.Module(body=keep, type_ignores=[]), "helpers.py", "exec"), namespace)
    arch = ast.parse((repo / "tests" / "unit" / "test_architecture_invariants.py").read_text())
    arch.body = [n for n in arch.body if not (isinstance(n, ast.ImportFrom) and n.module == "tests.helpers")]
    exec(compile(arch, "test_architecture_invariants.py", "exec"), namespace)
    guard = {"__file__": str(root / "tests" / "unit" / "test_len_guardrail.py"), "__name__": "painted_len"}
    exec(
        compile((repo / "tests" / "unit" / "test_len_guardrail.py").read_text(), "test_len_guardrail.py", "exec"), guard
    )
    namespace["len_guardrail"] = guard
    return namespace


ORIGINALS = {
    "layer core": "test_core_is_self_contained",
    "layer views": "test_views_do_not_import_cli_or_tui",
    "layer cli": "test_cli_does_not_import_tui",
    "layer tui": "test_tui_does_not_import_views_or_cli",
    "flag-free": "test_vocabulary_does_not_import_cli_or_argparse",
    "runtime deps": "test_runtime_imports_are_stdlib_or_allowlisted",
    "private symbols": "test_public_modules_do_not_import_private_symbols_from_siblings",
    "frozen dataclasses": "test_dataclasses_frozen_unless_allowlisted",
    "raise sites": "test_raise_sites_use_painted_exception_classes",
    "block rows": "test_block_rows_private_not_accessed_outside_block",
}


def run_original(originals: dict, rule: str) -> None:
    if rule == "len guardrail":
        originals["len_guardrail"]["test_no_new_len_on_text_variables_in_display_modules"]()
    else:
        originals[ORIGINALS[rule]]()
        if rule == "flag-free":
            originals["test_refs_does_not_import_cli_or_argparse"]()


@real
def test_real_painted_is_clean_under_both_the_originals_and_the_port():
    repo = Path(PAINTED_REPO or "")
    originals = painted_originals(repo)
    tree = real_ex.load(repo)
    for name, rule in real_rules.items():
        run_original(originals, name)
        assert rule(tree).findings == (), rule(tree).render()


@real
def test_real_painted_populations_match_the_originals():
    repo = Path(PAINTED_REPO or "")
    originals = painted_originals(repo)
    tree = real_ex.load(repo)
    src = repo / "src"
    # Which layers each file imports: painted's walker and `_layer_of` against the port's edges.
    layer_of = originals["_layer_of"]
    files = sorted((src / "painted").rglob("*.py"))
    theirs = {
        file.relative_to(repo).as_posix(): {
            layer_of(m) for m in originals["_iter_imported_modules"](src, file) if m.split(".")[0] == "painted"
        }
        for file in files
    }
    ours: dict[str, set[str]] = {path: set() for path in theirs}
    for edge in tree.edges(real_ex.ALL):
        if edge.target.split(".")[0] == "painted":
            ours[edge.path].add(layer_of(edge.target))
    assert ours == theirs
    # Runtime third-party roots, per file.
    roots = {f.relative_to(repo).as_posix(): originals["_runtime_top_packages"](f) - {"painted"} for f in files}
    ours_roots = {path: set() for path in roots}
    for edge in tree.edges(frozenset({"eager", "lazy"})):
        if not edge.target.startswith("painted"):
            ours_roots[edge.path].add(edge.target.split(".")[0])
    assert ours_roots == roots
    # The len() guardrail is exact both ways, so a passing original's population is its ALLOWLIST.
    allowlist = originals["len_guardrail"]["ALLOWLIST"]
    modules = [
        p.removeprefix("src/").removesuffix(".py").replace("/", ".") for p in originals["len_guardrail"]["_REL_PATHS"]
    ]
    hits = tree.hits(real_ex.Matcher(real_ex._len_on_text, descend=True), within=modules)
    projected: dict[tuple[str, str, str], int] = {}
    for hit in hits:  # painted keys on (repo path, innermost function name, call source)
        key = (hit.path, hit.scope.rpartition(".")[2], hit.label)
        projected[key] = projected.get(key, 0) + 1
    assert projected == allowlist
    assert sum(real_ex.len_guardrail(tree).found.values()) == sum(allowlist.values())


@real
@pytest.mark.parametrize("planted", sorted(PLANTS))
def test_a_planted_violation_in_a_copy_of_painted_fails_both(planted, tmp_path):
    repo = Path(PAINTED_REPO or "")
    shutil.copytree(
        repo / "src" / "painted", tmp_path / "src" / "painted", ignore=shutil.ignore_patterns("__pycache__", "*.md")
    )
    path, line = PLANTS[planted]
    path, line = path.replace("textkit", "painted"), line.replace("textkit", "painted")
    target = tmp_path / "src" / path
    target.write_text(target.read_text() + "\n" + line + "\n")
    with pytest.raises(AssertionError):
        run_original(painted_originals(tmp_path), planted)
    tree = real_ex.load(tmp_path)
    assert real_rules[planted](tree).findings, f"the port missed the plant for {planted}"
