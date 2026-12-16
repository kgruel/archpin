"""The parsed package: modules, scopes, import edges and matcher hits.

A `Tree` parses every source once. Everything else is a walk over those parses:
`edges()` classifies import statements, `hits()` runs a matcher over every node.
Nothing here imports or runs the code it reads.
"""

from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from importlib.util import resolve_name
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from ._match import Matcher, MatchFn

Kind = Literal["eager", "lazy", "typing", "dynamic"]
"""How an import edge executes: at module import, inside a def, only for type checkers, or through a literal
`import_module`/`__import__` call."""

RUNTIME: frozenset[Kind] = frozenset[Kind]({"eager", "lazy", "dynamic"})
ALL: frozenset[Kind] = frozenset[Kind]({"eager", "lazy", "dynamic", "typing"})

MODULE_SCOPE = "<module>"
DYNAMIC_IMPORTERS = frozenset({"import_module", "__import__"})
FILE_LOADERS = frozenset({"spec_from_file_location"})


@dataclass(frozen=True)
class Edge:
    """One import of `target` by `module`, at `path:line`.

    `target` is the absolute module the statement reaches: relative imports are resolved, and
    `from pkg import sub` names `pkg.sub` when that is a module in the tree. `name` is what the
    statement takes *from* `target` (`from target import name`); it is None when `target` itself
    is the imported module.
    """

    module: str
    scope: str
    target: str
    name: str | None
    kind: Kind
    path: str
    line: int


@dataclass(frozen=True, order=True)
class Hit:
    """One match of a matcher: `label` at `path:line`, inside `scope` of `module`."""

    module: str
    scope: str
    label: str
    path: str
    line: int


@dataclass(frozen=True, eq=False)
class Scope:
    """Where a node sits, as a matcher sees it.

    `qualname` is the innermost enclosing def or class (`Cls.meth`, `outer.inner`), or `<module>`.
    Everything inside a `def` statement belongs to that def, its decorators and defaults included.
    `source` is the module's full text, for `ast.get_source_segment(scope.source, node)`.
    """

    module: str
    path: str
    qualname: str
    source: str
    docstrings: frozenset[int] = field(repr=False)

    def is_docstring(self, node: ast.AST) -> bool:
        """True for the string node that is a module, class or function docstring."""
        return id(node) in self.docstrings


@dataclass(frozen=True)
class Problem:
    """Input the tree could not read. Reported by every rule; never allowlistable."""

    kind: str
    key: str
    where: str
    detail: str
    fix: str


@dataclass(frozen=True, eq=False)
class _Module:
    name: str
    path: str
    source: str
    is_package: bool
    tree: ast.Module | None
    docstrings: frozenset[int]

    @property
    def package(self) -> str:
        return self.name if self.is_package else self.name.rpartition(".")[0]


def literal_text(node: ast.AST) -> str | None:
    """The static text of a string literal, or None if the node is not one.

    An f-string contributes its constant segments, so `f"file:{p}?mode=ro&immutable=1"` yields
    `file:?mode=ro&immutable=1`, and a SQL statement keeps its keywords. An f-string made entirely
    of interpolations yields `""`, not `None`.
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value for part in node.values if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    return None


def docstring_ids(tree: ast.Module) -> set[int]:
    """Node ids of every docstring in `tree`: the first statement of a module, class, or function.

    Any other bare string statement is left visible.
    """
    ids = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if ast.get_docstring(node, clean=False) is None:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr):
            ids.add(id(first.value))
    return ids


def is_type_checking(test: ast.expr) -> bool:
    """`if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`; any other test is runtime."""
    return (
        isinstance(test, ast.Name)
        and test.id == "TYPE_CHECKING"
        or isinstance(test, ast.Attribute)
        and test.attr == "TYPE_CHECKING"
    )


def called_name(func: ast.expr) -> str | None:
    """The bare name of a callee: `f` for both `f()` and `mod.f()`."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _text(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def dynamic_target(call: ast.Call) -> tuple[str, tuple[str, ...]] | None:
    """What a literal `import_module("a.b")` or `__import__("a.b", ...)` imports: the module, and the names a
    literal `fromlist` takes from it (as `from a.b import x` would). None when that is computed.

    A relative name, a `level`, a non-literal `fromlist`, or `*`/`**` arguments make the call computed: it is
    classified, never chased.
    """
    called, name = called_name(call.func), _text(call.args[0] if call.args else None)
    if called not in DYNAMIC_IMPORTERS or not name or name.startswith("."):
        return None
    if called == "import_module":
        return name, ()
    keywords = {k.arg: k.value for k in call.keywords}
    if len(call.args) > 4 or {"level", None} & keywords.keys() or any(isinstance(a, ast.Starred) for a in call.args):
        return None
    fromlist = call.args[3] if len(call.args) == 4 else keywords.get("fromlist")
    if fromlist is None or isinstance(fromlist, ast.Constant) and fromlist.value is None:
        return name, ()
    if not isinstance(fromlist, ast.List | ast.Tuple):
        return None
    names = tuple(n for n in map(_text, fromlist.elts) if n is not None)
    return (name, names) if len(names) == len(fromlist.elts) else None


def matches(pattern: str, module: str) -> bool:
    """`a.b` names exactly module `a.b`; `a.b.*` names `a.b` and every module below it."""
    if pattern.endswith(".*"):
        base = pattern[:-2]
        return module == base or module.startswith(base + ".")
    return module == pattern


def _decode(data: bytes, encoding: str, errors: str = "strict") -> str:
    """Bytes as text with universal newlines, as `open()` reads a source file."""
    return io.TextIOWrapper(io.BytesIO(data), encoding, errors=errors).read()


def physical_lines(source: str) -> int:
    return source.count("\n") + (1 if source and not source.endswith("\n") else 0)


NOT_CODE = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT})


def code_lines(source: str) -> int:
    """Lines holding a token other than a comment: blank and comment-only lines are not code; docstrings are.
    A source that does not tokenize counts its physical lines (it is already an UNPARSABLE finding)."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError):
        return physical_lines(source)
    return len({n for t in tokens if t.type not in NOT_CODE and t.string for n in range(t.start[0], t.end[0] + 1)})


class Tree:
    """Every Python source of one or more packages, parsed once."""

    def __init__(self, files: Iterable[tuple[str, str, str | bytes]]) -> None:
        """Build from (module, path, source) triples, the source as text or as a file's bytes.

        `load` and `from_sources` derive the module names from paths. Call this directly to name the modules
        yourself, for example to put several same-named `tests/` directories in one tree."""
        by_name: dict[str, _Module] = {}
        problems: list[Problem] = []
        for name, path, raw in files:
            if name in by_name:
                raise ValueError(
                    f"module {name!r} comes from both {by_name[name].path} and {path}: "
                    "load them as separate trees, or name the modules with Tree(files)"
                )
            source = raw if isinstance(raw, str) else _decode(raw, "utf-8", "replace")  # if the bytes do not decode
            try:
                if isinstance(raw, bytes):  # as Python reads a source file: its PEP 263 coding cookie, else UTF-8
                    source = _decode(raw, tokenize.detect_encoding(io.BytesIO(raw).readline)[0])
                parsed: ast.Module | None = ast.parse(source, filename=path)
            # UnicodeDecodeError is a ValueError; a cookie naming a non-text codec (hex, zlib) is a LookupError
            except (SyntaxError, ValueError, LookupError, RecursionError) as exc:
                parsed = None
                line = getattr(exc, "lineno", None) or 0
                problems.append(
                    Problem(
                        "UNPARSABLE",
                        path,
                        f"{path}:{line}",
                        f"{type(exc).__name__}: {getattr(exc, 'msg', exc)}",
                        "fix the source so it parses; until then no rule can see this module",
                    )
                )
            docstrings = frozenset(docstring_ids(parsed)) if parsed is not None else frozenset()
            is_package = PureWindowsPath(path).name == "__init__.py"  # splits on `/` and on `\`
            by_name[name] = _Module(name, path, source, is_package, parsed, docstrings)
        self._modules = dict(sorted(by_name.items()))
        self.modules: frozenset[str] = frozenset(self._modules)
        self._edges: list[Edge] = []
        for mod in self._modules.values():
            self._edges.extend(self._module_edges(mod, problems))
        self._edges.sort(key=lambda e: (e.module, e.path, e.line, e.target, e.name or "", e.kind, e.scope))
        self._problems: tuple[Problem, ...] = tuple(sorted(problems, key=lambda p: (p.kind, p.key, p.where)))

    @classmethod
    def load(cls, *packages: Path, repo: Path) -> Tree:
        """Parse every `.py` under each package directory. Paths are kept relative to `repo`, POSIX style."""
        files = []
        for package in packages:
            package = Path(package).resolve()
            if not package.is_dir():
                raise ValueError(f"{package} is not a package directory")
            for file in sorted(p for p in package.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts):
                parts = file.relative_to(package).with_suffix("").parts
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                name = ".".join((package.name, *parts))
                path = file.relative_to(Path(repo).resolve()).as_posix()
                files.append((name, path, file.read_bytes()))
        return cls(files)

    @classmethod
    def from_sources(cls, sources: Mapping[str, str]) -> Tree:
        """A tree from source text keyed by POSIX path relative to the import root.

        `"pkg/__init__.py"` is package `pkg`, `"pkg/mod.py"` is module `pkg.mod`. The keys are also
        the paths every finding and `lines()` report.
        """
        files = []
        for path, source in sources.items():
            parts = path.removesuffix(".py").split("/")
            if not path.endswith(".py") or "\\" in path or any(not part or "." in part for part in parts):
                raise ValueError(f"from_sources keys are relative POSIX paths of .py modules, got {path!r}")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if not parts:
                raise ValueError(f"{path!r} names no module")
            files.append((".".join(parts), path, source))
        return cls(files)

    def lines(self, *, code: bool = False) -> Mapping[str, int]:
        """Lines per source path: physical lines, or with `code=True` only lines that hold code (no blank or
        comment-only lines; docstrings count)."""
        count = code_lines if code else physical_lines
        return {mod.path: count(mod.source) for mod in self._modules.values()}

    def edges(self, kinds: frozenset[Kind] = RUNTIME) -> list[Edge]:
        """Every import statement (and literal dynamic import) of the given kinds, one per imported name."""
        return [edge for edge in self._edges if edge.kind in kinds]

    def hits(self, match: Matcher | MatchFn, *, within: Iterable[str] = (), exclude: Iterable[str] = ()) -> list[Hit]:
        """Every node `match` labels, in the selected modules (all of them when `within` is empty)."""
        return self._hits(match, within, exclude, typing=True)

    def _hits(
        self, match: Matcher | MatchFn, within: Iterable[str], exclude: Iterable[str], *, typing: bool
    ) -> list[Hit]:
        """`hits()`, leaving out `if TYPE_CHECKING:` bodies (and everything in them) unless `typing`."""
        from ._match import as_matcher

        matcher = as_matcher(match)
        found: list[Hit] = []
        for mod in self._select(within, exclude):

            def on_node(node: ast.AST, scope: Scope, kind: Kind, line: int, mod: _Module = mod) -> bool:
                if kind == "typing" and not typing:
                    return False
                labels = _labels(matcher.find(node, scope))
                found.extend(Hit(mod.name, scope.qualname, label, mod.path, line) for label in labels)
                return matcher.descend or not labels

            _traverse(mod, on_node)
        return sorted(found)

    def _module_path(self, module: str) -> str:
        return self._modules[module].path

    def _select(self, within: Iterable[str], exclude: Iterable[str]) -> list[_Module]:
        within, exclude = tuple(within), tuple(exclude)
        return [
            mod
            for mod in self._modules.values()
            if (not within or any(matches(p, mod.name) for p in within))
            and not any(matches(p, mod.name) for p in exclude)
        ]

    def _module_edges(self, mod: _Module, problems: list[Problem]) -> Iterator[Edge]:
        if mod.tree is None:
            return
        found: list[Edge] = []

        def on_node(node: ast.AST, scope: Scope, kind: Kind, line: int) -> bool:
            def edge(target: str, name: str | None, edge_kind: Kind = kind) -> None:
                found.append(Edge(mod.name, scope.qualname, target, name, edge_kind, mod.path, line))

            def take(base: str, names: Iterable[str], edge_kind: Kind = kind) -> None:
                """`from base import name`: an edge to `base.name` when that is a module of the tree."""
                for name in names:
                    if f"{base}.{name}" in self.modules:
                        edge(f"{base}.{name}", None, edge_kind)
                    else:
                        edge(base, name, edge_kind)

            if isinstance(node, ast.Import):
                for alias in node.names:
                    edge(alias.name, None)
            elif isinstance(node, ast.ImportFrom):
                spec = "." * node.level + (node.module or "")
                try:
                    base = resolve_name(spec, mod.package)
                except (ImportError, ValueError):
                    problems.append(
                        Problem(
                            "UNRESOLVABLE",
                            f"{mod.name} -> {spec}",
                            f"{mod.path}:{line}",
                            f"relative import {spec!r} reaches past the top of package {mod.package or '(none)'}",
                            "this import fails at run time; fix the number of dots or the module name",
                        )
                    )
                    return True
                take(base, [alias.name for alias in node.names])
            elif isinstance(node, ast.Call) and (target := dynamic_target(node)) is not None:
                module, names = target
                dynamic: Kind = "typing" if kind == "typing" else "dynamic"  # under TYPE_CHECKING it never runs
                if names:
                    take(module, names, dynamic)
                else:
                    edge(module, None, dynamic)
            return True

        _traverse(mod, on_node)
        yield from found


def _labels(result: str | Iterable[str] | None) -> tuple[str, ...]:
    if result is None:
        return ()
    if isinstance(result, str):
        return (result,)
    return tuple(result)


def _traverse(mod: _Module, on_node: Callable[[ast.AST, Scope, Kind, int], bool]) -> None:
    """Call `on_node(node, scope, kind, line)` for every node below the module, in source order.

    Scope is rebound at each def and class, so a node is attributed to exactly one scope. `kind` is
    `lazy` inside a def, `typing` inside an `if TYPE_CHECKING:` body (its `else` keeps the outer
    kind), and `eager` otherwise. Children are visited unless `on_node` returns False. The walk uses
    `ast.iter_child_nodes`, so no grammar field is skipped by omission.
    """
    if mod.tree is None:
        return
    scopes: dict[str, Scope] = {}

    def scope_for(qualname: str) -> Scope:
        if qualname not in scopes:
            scopes[qualname] = Scope(mod.name, mod.path, qualname, mod.source, mod.docstrings)
        return scopes[qualname]

    # An explicit stack, not recursion: valid source can nest deeper than Python's recursion limit.
    top = scope_for(MODULE_SCOPE)
    stack: list[tuple[ast.AST, Scope, Kind, int]] = [(c, top, "eager", 1) for c in ast.iter_child_nodes(mod.tree)]
    stack.reverse()
    while stack:
        node, scope, kind, line = stack.pop()
        line = getattr(node, "lineno", None) or line
        if not on_node(node, scope, kind, line):
            continue
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            qualname = node.name if scope.qualname == MODULE_SCOPE else f"{scope.qualname}.{node.name}"
            inner: Kind = kind if kind == "typing" or isinstance(node, ast.ClassDef) else "lazy"
            below = [(c, scope_for(qualname), inner, line) for c in ast.iter_child_nodes(node)]
        elif isinstance(node, ast.If) and is_type_checking(node.test):
            below = [(node.test, scope, kind, line)]
            below += [(s, scope, "typing", line) for s in node.body] + [(s, scope, kind, line) for s in node.orelse]
        else:
            below = [(c, scope, kind, line) for c in ast.iter_child_nodes(node)]
        stack.extend(reversed(below))
