"""Matchers: what a site sweep looks for, and whether it keeps walking after a match."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from ._tree import DYNAMIC_IMPORTERS, FILE_LOADERS, Scope, called_name, dynamic_target, literal_text

Labels = str | Iterable[str] | None
MatchFn = Callable[[ast.AST, Scope], Labels]


@dataclass(frozen=True)
class Matcher:
    """A site predicate and its descent policy.

    `find(node, scope)` returns the label(s) to count the node under, or None. Each label returned
    is one hit, so one node may count under several labels. After a match the walk stops at the
    node unless `descend` is True: stopping keeps an f-string's segments from counting again under
    the string that already matched; descending keeps a call nested in another call's argument
    visible. A plain function passed where a matcher is expected is `Matcher(fn)`, which stops.
    """

    find: MatchFn
    descend: bool = False

    def __call__(self, node: ast.AST, scope: Scope) -> Labels:
        return self.find(node, scope)


def as_matcher(match: Matcher | MatchFn) -> Matcher:
    return match if isinstance(match, Matcher) else Matcher(match)


def _renamed(alias: ast.alias) -> str | None:
    """The imported name when the import renames it (`import f as g`); None for `f` or `f as f`."""
    base = alias.name.rpartition(".")[2]
    return base if alias.asname not in (None, base) else None


def call_to(*names: str) -> Matcher:
    """A call to any of `names` as `f()` or `x.f()`, labelled by the name.

    Importing one of the names under another name (`from m import f as g`) is itself a hit: the
    calls through `g` are invisible, so the rename is where the population is. An identity rename
    (`f as f`) is not. Descends, so `f(f(x))` is two hits.
    """
    wanted = frozenset(names)

    def find(node: ast.AST, scope: Scope) -> str | None:
        if isinstance(node, ast.Call):
            called = called_name(node.func)
            return called if called in wanted else None
        if isinstance(node, ast.alias):
            renamed = _renamed(node)
            return renamed if renamed in wanted else None
        return None

    return Matcher(find, descend=True)


def literal(regex: str | re.Pattern[str], *, label: str) -> Matcher:
    """A string constant or f-string whose static text matches `regex`; docstrings never count.

    An f-string is read as its constant segments joined. Stops at a match, so a matching f-string
    counts once.
    """
    pattern = re.compile(regex) if isinstance(regex, str) else regex

    def find(node: ast.AST, scope: Scope) -> str | None:
        if scope.is_docstring(node):
            return None
        text = literal_text(node)
        return label if text is not None and pattern.search(text) else None

    return Matcher(find)


def ref_to(*names: str) -> Matcher:
    """Any reference to one of `names`: a bare name, an attribute, or an imported name.

    Descends, so a matched `x.name` still shows `x` and anything inside the receiver.
    """
    wanted = frozenset(names)

    def find(node: ast.AST, scope: Scope) -> str | None:
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.alias):
            name = node.name.rpartition(".")[2]
        else:
            return None
        return name if name in wanted else None

    return Matcher(find, descend=True)


def _computed_import(node: ast.AST, scope: Scope) -> str | None:
    if isinstance(node, ast.Call):
        called = called_name(node.func)
        if called in FILE_LOADERS:
            return called
        if called in DYNAMIC_IMPORTERS:
            return called if dynamic_target(node) is None else None
        return None
    if isinstance(node, ast.alias):
        renamed = _renamed(node)
        return renamed if renamed in DYNAMIC_IMPORTERS | FILE_LOADERS else None
    return None


COMPUTED_IMPORT = Matcher(_computed_import, descend=True)
"""An import no edge can describe: `import_module`/`__import__` with a non-literal or relative target,
`__import__` with a level, a non-literal fromlist or `*`/`**` arguments, any `spec_from_file_location`, and
any rename of those three (`from importlib import import_module as _im`), whose calls cannot be seen.
Labelled by the function's name."""
