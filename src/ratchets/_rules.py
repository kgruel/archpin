"""The rules: layers, allow-only/forbidden imports, and counted sites. Each ends in the ledger."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from graphlib import CycleError, TopologicalSorter
from typing import Literal

from ._ledger import Allow, Door, Finding, Report, ledger, sort_findings
from ._match import COMPUTED_IMPORT, Matcher, MatchFn
from ._tree import RUNTIME, Hit, Kind, Tree, matches


def _problems(tree: Tree, rule: str) -> list[Finding]:
    return [Finding(rule, p.kind, p.key, p.where, p.detail, p.fix) for p in tree._problems]


def _declaration(rule: str, key: str, detail: str, fix: str) -> Finding:
    return Finding(rule, "DECLARATION", key, "rule declaration", detail, fix)


def _unmatched(tree: Tree, rule: str, label: str, patterns: Iterable[str]) -> list[Finding]:
    """A pattern that names no module is a rule that silently checks nothing there."""
    return [
        _declaration(
            rule,
            pattern,
            f"{label} pattern {pattern!r} matches no module in the tree",
            "fix or delete the pattern (`a.b` is exactly that module, `a.b.*` is it and everything below)",
        )
        for pattern in patterns
        if not any(matches(pattern, module) for module in tree.modules)
    ]


def _selection(
    tree: Tree, rule: str, within: tuple[str, ...], exclude: tuple[str, ...]
) -> tuple[set[str], list[Finding]]:
    """The selected modules, and a DECLARATION for each way the selection makes the rule check nothing."""
    findings = _unmatched(tree, rule, "within", within) + _unmatched(tree, rule, "exclude", exclude)
    selected = {mod.name for mod in tree._select(within, exclude)}
    if not selected and not findings and (within or exclude):
        findings.append(
            _declaration(
                rule,
                "selection",
                f"within={list(within)} less exclude={list(exclude)} leaves no module",
                "the rule checks nothing: narrow exclude= or widen within=",
            )
        )
    return selected, findings


def _site_key(hit: Hit, per: str) -> str:
    return f"{hit.module}[{hit.label}]" if per == "module" else f"{hit.module}::{hit.scope}[{hit.label}]"


def _count(hits: list[Hit], per: str) -> tuple[dict[str, int], dict[str, str]]:
    found: dict[str, int] = {}
    where: dict[str, str] = {}
    for hit in hits:
        key = _site_key(hit, per)
        found[key] = found.get(key, 0) + 1
        where.setdefault(key, f"{hit.path}:{hit.line}")
    return found, where


def _unresolved(
    tree: Tree, rule: str, allow: Allow, kinds: frozenset[Kind], within: Iterable[str] = (), exclude: Iterable[str] = ()
) -> tuple[dict[str, int], list[Finding]]:
    """Computed imports held against `allow`; those under `if TYPE_CHECKING:` only when `kinds` has typing."""
    found, where = _count(tree._hits(COMPUTED_IMPORT, within, exclude, typing="typing" in kinds), "scope")
    findings = ledger(
        found,
        rule=rule,
        allow=allow,
        where=where,
        fix="this import is invisible to the rule: import the module literally, or declare the site in unresolved= "
        "with why it cannot break the rule",
        allowlist="unresolved allowlist",
    )
    return found, findings


def sites(
    tree: Tree,
    match: Matcher | MatchFn,
    *,
    rule: str,
    fix: str,
    allow: Allow = Allow(),
    doors: Mapping[str, Door] | None = None,
    per: Literal["scope", "module"] = "scope",
    within: Iterable[str] = (),
    exclude: Iterable[str] = (),
) -> Report:
    """Every site `match` labels, counted per `module::scope[label]` (or `module[label]`), held exactly
    against `doors` (permanent owners) and `allow` (shrink-only exemptions)."""
    within, exclude = tuple(within), tuple(exclude)
    selected, declared = _selection(tree, rule, within, exclude)
    findings = _problems(tree, rule) + declared
    found, where = _count(tree.hits(match, within=within, exclude=exclude), per)
    findings += ledger(found, rule=rule, fix=fix, allow=allow, doors=doors, where=where)
    return Report(rule, len(selected), tuple(sort_findings(findings)), found)


def _covered(name: str, entries: Iterable[str]) -> bool:
    return any(name == e or name.startswith(e + ".") for e in entries)


def imports(
    tree: Tree,
    *,
    rule: str,
    within: Iterable[str],
    fix: str,
    forbid: Iterable[str] = (),
    only: Iterable[str] | None = None,
    stdlib: bool = True,
    kinds: frozenset[Kind] = RUNTIME,
    allow: Allow = Allow(),
    exclude: Iterable[str] = (),
    unresolved: Allow | None = None,
) -> Report:
    """Imports by the selected modules that `forbid` names, or that `only` does not.

    An entry covers itself and everything below it. `stdlib=True` admits the standard library
    under `only`. `from pkg import name` is checked as `pkg.name` when `pkg` is a strict parent of
    an entry, so `from urllib import parse` and `from urllib import request` are told apart; and
    `from pkg import *` is forbidden when an entry of `forbid` is below `pkg`.
    Keys are `module -> imported`, counted once each. Computed imports (`COMPUTED_IMPORT`) in the
    selection are held against `unresolved`; when it is None they are checked against an empty
    allowlist if `only` is given (an allow-only claim cannot see past them) and ignored otherwise.
    """
    within, exclude, forbid = tuple(within), tuple(exclude), tuple(forbid)
    only = None if only is None else tuple(only)
    selected, declared = _selection(tree, rule, within, exclude)
    findings = _problems(tree, rule) + declared
    if not forbid and only is None:
        findings.append(
            _declaration(
                rule,
                "imports()",
                "neither forbid= nor only= is given, so nothing is checked",
                "state what the selected modules must not, or may only, import",
            )
        )
    entries = forbid + (only or ())
    found: dict[str, int] = {}
    where: dict[str, str] = {}
    for edge in tree.edges(kinds):
        if edge.module not in selected:
            continue
        name = edge.target
        if edge.name is not None and any(e.startswith(edge.target + ".") for e in entries):
            name = f"{edge.target}.{edge.name}"
        # `from pkg import *` can bind any module below pkg, and ratchets does not read `__all__`.
        star = edge.name == "*" and any(e.startswith(edge.target + ".") for e in forbid)
        allowed = (
            not star
            and not _covered(name, forbid)
            and (only is None or _covered(name, only) or stdlib and name.split(".")[0] in sys.stdlib_module_names)
        )
        if not allowed:
            key = f"{edge.module} -> {name}"
            found[key] = 1
            where.setdefault(key, f"{edge.path}:{edge.line}")
    findings += ledger(found, rule=rule, fix=fix, allow=allow, where=where)
    if unresolved is not None or only is not None:
        computed, computed_findings = _unresolved(tree, rule, unresolved or Allow(), kinds, within, exclude)
        found.update(computed)
        findings += computed_findings
    return Report(rule, len(selected), tuple(sort_findings(findings)), found)


def layers(
    tree: Tree,
    *,
    rule: str,
    groups: Mapping[str, Iterable[str]],
    may_import: Mapping[str, Iterable[str]],
    kinds: frozenset[Kind] = RUNTIME,
    allow: Allow = Allow(),
    unresolved: Allow = Allow(),
) -> Report:
    """Every module belongs to one group; a group imports only itself and what `may_import` lists.

    Group patterns: `a.b` is exactly that module, `a.b.*` is it and everything below; an exact
    pattern beats a subtree, a deeper subtree beats a shallower one. An ungrouped module fails, as
    does an import of an ungrouped module under the tree's own top-level packages. The group graph
    must be acyclic. Every computed import of the given `kinds` must be declared in `unresolved`,
    because no edge can say what it reaches.
    """
    findings = _problems(tree, rule)
    groups = {g: tuple(p) for g, p in groups.items()}
    may = {g: frozenset(d) for g, d in may_import.items()}
    owner = [(pattern, group) for group, patterns in sorted(groups.items()) for pattern in patterns]
    for group, patterns in sorted(groups.items()):
        findings += _unmatched(tree, rule, f"group {group!r}", patterns)
    for group, deps in sorted(may.items()):
        for name in sorted({group, *deps} - set(groups)):
            findings.append(
                _declaration(
                    rule,
                    name,
                    f"may_import[{group!r}] names undeclared group {name!r}",
                    "declare the group in groups= or remove the name",
                )
            )
    try:
        tuple(TopologicalSorter({g: sorted(may[g] - {g}) for g in sorted(may)}).static_order())  # sorted: one report
    except CycleError as exc:
        # TopologicalSorter takes {node: predecessors}, so CycleError lists edges reversed from may_import.
        cycle = " -> ".join(reversed(exc.args[1]))
        findings.append(
            Finding(
                rule,
                "CYCLE",
                cycle,
                "may_import",
                "the allowed group graph has a cycle",
                "a layer order is acyclic: remove one of these allowances",
            )
        )

    cache: dict[str, tuple[str | None, frozenset[str]]] = {}

    def assign(module: str) -> tuple[str | None, frozenset[str]]:
        """The module's group, and every group tied for it (more than one is an ambiguous declaration)."""
        if module not in cache:
            best = -1.0
            tied: set[str] = set()
            for pattern, group in owner:
                if matches(pattern, module):
                    rank = float(pattern.count(".")) if pattern.endswith(".*") else float("inf")
                    if rank > best:
                        best, tied = rank, {group}
                    elif rank == best:
                        tied.add(group)
            cache[module] = (next(iter(tied)) if len(tied) == 1 else None, frozenset(tied))
        return cache[module]

    roots = {m.split(".")[0] for m in tree.modules}
    for module in sorted(tree.modules):
        group, tied = assign(module)
        if len(tied) > 1:
            findings.append(
                _declaration(
                    rule,
                    module,
                    f"equally specific patterns put it in {sorted(tied)}",
                    "give the module one most-specific pattern",
                )
            )
        elif group is None:
            findings.append(
                Finding(
                    rule,
                    "UNGROUPED",
                    module,
                    tree._module_path(module),
                    "module belongs to no group",
                    "add it to a group (`a.b` exactly, `a.b.*` for a subtree)",
                )
            )
    found: dict[str, int] = {}
    where: dict[str, str] = {}
    notes: dict[str, str] = {}
    ungrouped: set[str] = set()
    for edge in tree.edges(kinds):
        if edge.target.split(".")[0] not in roots or edge.target == edge.module:
            continue
        source = assign(edge.module)[0]
        if source is None:
            continue
        target, tied = assign(edge.target)
        key = f"{edge.module} -> {edge.target}"
        if target is None:
            if tied or key in ungrouped:  # a tie is already a DECLARATION; an edge is reported once
                continue
            ungrouped.add(key)
            findings.append(
                Finding(
                    rule,
                    "UNGROUPED",
                    key,
                    f"{edge.path}:{edge.line}",
                    f"{edge.target} belongs to no group",
                    "add it to a group",
                )
            )
            continue
        if target == source or target in may.get(source, ()):
            continue
        found[key] = 1
        where.setdefault(key, f"{edge.path}:{edge.line}")
        allowed = ", ".join(sorted(may.get(source, ()))) or "nothing else"
        notes[key] = f"{source} -> {target}; {source} may import: {allowed}"
    findings += ledger(
        found,
        rule=rule,
        allow=allow,
        where=where,
        notes=notes,
        fix="route the import through a group the source may import; if the source group truly needs the target "
        "group, that is a layering decision: add it to may_import",
    )
    computed, computed_findings = _unresolved(tree, rule, unresolved, kinds)
    found.update(computed)
    findings += computed_findings
    return Report(rule, len(tree.modules), tuple(sort_findings(findings)), found)
