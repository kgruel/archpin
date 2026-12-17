"""Architecture rules for a layered package, written on archpin.

Layer boundaries, two flag-free modules, runtime dependencies, private sibling symbols, dataclass
freezing, bare raises, a private attribute and a `len()` guardrail, over a package named `textkit`
with layers core <- views <- cli <- tui. Nothing is imported or modified: the rules read a checkout.

Run it against a checkout:  python examples/layered_package/layered_architecture.py /path/to/checkout
In a project each rule would be one test:  `@pytest.mark.parametrize("rule", RULES)`.
"""

import ast
import re
import sys
from importlib.util import resolve_name
from pathlib import Path

from archpin import ALL, Allow, Exempt, Matcher, Report, Scope, Tree, imports, sites


def load(repo: Path) -> Tree:
    return Tree.load(repo / "src" / "textkit", repo=repo)


# --- Layers: core <- views <- cli <- tui; each may use core and the root modules -------------
FORBID = {
    "core": ["textkit.views", "textkit.cli", "textkit.tui"],
    "views": ["textkit.cli", "textkit.tui"],
    "cli": ["textkit.tui", "textkit.views"],
    "tui": ["textkit.views", "textkit.cli"],
}
# Never past two seams: a third means extracting a delivery layer.
SEAMS = Allow(
    pin=2,
    entries={
        "textkit.cli.stream_surface -> textkit.tui.surface": Exempt(
            "StreamSurface hosts a fetch_stream on tui's Surface"
        ),
        "textkit.cli.live_meter -> textkit.views": Exempt("both live tiers dress frames with views' cost_meter"),
    },
)


def layer(tree: Tree, name: str) -> Report:
    return imports(
        tree,
        rule=f"layer {name}",
        within=[f"textkit.{name}.*"],
        forbid=FORBID[name],
        kinds=ALL,
        fix="move the shared piece below the boundary",
        allow=SEAMS if name == "cli" else Allow(),
    )


# --- Vocabulary and refs modules generate no CLI flags ---------------------------------------
def flag_free(tree: Tree) -> Report:
    return imports(
        tree,
        rule="vocabulary and refs stay flag-free",
        within=["textkit.vocabulary", "textkit.refs"],
        forbid=["textkit.cli", "argparse"],
        kinds=ALL,
        fix="a mark classifies data; it is not user grammar",
    )


# --- Zero runtime dependencies beyond wcwidth ---------------------------------------------------
# The lazy facades resolve every name from a literal table of textkit modules; the demo loaders
# load demo files by path. None of them can reach a third-party package.
LAZY = "lazy facade: resolves names from its own table of textkit modules"
FACADES = Allow(
    pin=7,
    entries={
        "textkit::<module>[import_module]": Exempt(LAZY),
        "textkit.cli::<module>[import_module]": Exempt(LAZY),
        "textkit.core::<module>[import_module]": Exempt(LAZY),
        "textkit.views::__getattr__[import_module]": Exempt(LAZY),
        "textkit.views.lens::__getattr__[import_module]": Exempt(LAZY),
        "textkit.__main__::_tour_dispatch[spec_from_file_location]": Exempt("loads the demo tour by path"),
        "textkit._demo_cli::run_demo[spec_from_file_location]": Exempt("loads a demo file by path"),
    },
)


def runtime_deps(tree: Tree) -> Report:
    return imports(
        tree,
        rule="runtime deps",
        within=["textkit.*"],
        only=["textkit", "wcwidth"],
        unresolved=FACADES,
        fix="wcwidth is the one vetted runtime dependency: defer the import under TYPE_CHECKING or vet it",
    )


# --- Public modules do not import private symbols from siblings --------------------------------
SHARED_PRIVATES = {"textkit._color", "textkit.cli.complete"}  # deliberate intra-package sharing


def _private_import(node: ast.AST, scope: Scope) -> list[str] | None:
    file = scope.path.rpartition("/")[2]
    if not isinstance(node, ast.ImportFrom) or (file.startswith("_") and file != "__init__.py"):
        return None
    package = scope.module if file == "__init__.py" else scope.module.rpartition(".")[0]
    try:
        base = resolve_name("." * node.level + (node.module or ""), package)
    except (ImportError, ValueError):  # every rule already reports it as UNRESOLVABLE
        return None
    return [f"{base}:{a.name}" for a in node.names if a.name.startswith("_") and base not in SHARED_PRIVATES] or None


def private_symbols(tree: Tree) -> Report:
    return sites(
        tree,
        _private_import,
        rule="no private sibling symbols",
        per="module",
        exclude=["textkit.core.*"],
        fix="use the sibling's public name, or move the shared helper into a shared internal module",
    )


# --- Every dataclass is frozen unless named mutable --------------------------------------------
def _mutable_dataclass(node: ast.AST, scope: Scope) -> str | None:
    if not isinstance(node, ast.ClassDef):
        return None
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "dataclass":
            return node.name
        if (
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Name)
            and decorator.func.id == "dataclass"
        ):
            frozen = any(
                k.arg == "frozen" and isinstance(k.value, ast.Constant) and k.value.value is True
                for k in decorator.keywords
            )
            return None if frozen else node.name
    return None


def frozen_dataclasses(tree: Tree) -> Report:
    return sites(
        tree,
        Matcher(_mutable_dataclass, descend=True),
        rule="dataclasses are frozen",
        per="module",
        fix="add frozen=True",
        allow=Allow(
            pin=2,
            entries={
                "textkit._timer[FrameRecord]": Exempt("per-frame timing accumulator, mutated in place"),
                "textkit.cli.runner[CliRunner]": Exempt("runtime parser cache and callable handler holder"),
            },
        ),
    )


# --- Raise sites name a textkit exception class -----------------------------
def _bare_raise(node: ast.AST, scope: Scope) -> str | None:
    exc = node.exc if isinstance(node, ast.Raise) else None
    name = getattr(getattr(exc, "func", exc), "id", None)
    return name if name in {"ValueError", "RuntimeError"} else None


def raise_sites(tree: Tree) -> Report:
    return sites(
        tree,
        _bare_raise,
        rule="bare raises",
        per="module",
        fix="raise a textkit error",
        allow=Allow(pin=1, entries={"textkit._doc_pages[RuntimeError]": Exempt("dev-only docs server")}),
    )


# --- Block._rows is private to core/block.py ---------------------------------------------------
def block_rows(tree: Tree) -> Report:
    return sites(
        tree,
        lambda node, scope: "._rows" if isinstance(node, ast.Attribute) and node.attr == "_rows" else None,
        rule="Block._rows stays in block.py",
        exclude=["textkit.core.block"],
        fix="use Block's public API",
    )


# --- len() on text in display-critical modules is a width bug -----------------------------------
SUSPICIOUS = re.compile(
    r"(\.text\b|\btext\b|\btitle\b|\bcontent\b|\bword\b|\bkeys\b|\bkey\b|\bprefix\b|\bplaceholder\b|\bsummary\b|\bleaf\b|\bch\b)"
)


def _len_on_text(node: ast.AST, scope: Scope) -> str | None:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"):
        return None
    if len(node.args) != 1 or node.keywords:
        return None
    if not SUSPICIOUS.search(ast.get_source_segment(scope.source, node.args[0]) or ""):
        return None
    return ast.get_source_segment(scope.source, node) or "len(?)"


INDEX_NOT_WIDTH = "codepoint cursor bound, not a width measure"
LEN_ALLOW = Allow(
    pin=11,
    entries={
        "textkit.core.block::_take_runs_prefix[len(text)]": Exempt(INDEX_NOT_WIDTH, count=2),
        "textkit.core.block::_rest_runs[len(text)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState.insert[len(ch)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState.delete_forward[len(self.text)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState.move_right[len(self.text)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState.move_end[len(self.text)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState.set_text[len(text)]": Exempt(INDEX_NOT_WIDTH),
        "textkit.views.components._text_input::TextInputState._ensure_visible[len(text)]": Exempt(
            INDEX_NOT_WIDTH, count=3
        ),
    },
)


def len_guardrail(tree: Tree) -> Report:
    return sites(
        tree,
        Matcher(_len_on_text, descend=True),
        rule="len() is not display width",
        allow=LEN_ALLOW,
        within=[
            "textkit.core.block",
            "textkit.core.compose",
            "textkit.views.lens.shape",
            "textkit.views.components._text_input",
            "textkit.views.components._data_explorer",
        ],
        fix="measure display width with textkit._text_width (wcwidth semantics)",
    )


RULES = [
    *(lambda tree, name=name: layer(tree, name) for name in FORBID),
    flag_free,
    runtime_deps,
    private_symbols,
    frozen_dataclasses,
    raise_sites,
    block_rows,
    len_guardrail,
]


def main(argv: list[str]) -> int:
    tree = load(Path(argv[0]) if argv else Path.cwd())
    reports = [rule(tree) for rule in RULES]
    for report in reports:
        print(report.render())
    return 1 if any(report.findings for report in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
