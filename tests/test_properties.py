"""Hypothesis property tests and differential oracles for archpin."""

from __future__ import annotations

import ast
import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from archpin import (
    ALL,
    COMPUTED_IMPORT,
    RUNTIME,
    Allow,
    Door,
    Exempt,
    Finding,
    Kind,
    Matcher,
    Report,
    Tree,
    call_to,
    imports,
    layers,
    literal,
    literal_text,
    ref_to,
    sites,
)
from archpin._ledger import KINDS

FAST = settings(max_examples=50, deadline=None)


# ---------------------------------------------------------------------------
# Synthetic Python package generator & pure-Python reference graph oracles
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModSpec:
    name: str
    path: str
    is_package: bool
    package: str


@dataclass(frozen=True)
class ExpectedEdge:
    module: str
    scope: str
    target: str
    name: str | None
    kind: Kind
    line: int


@dataclass(frozen=True)
class ExpectedComputed:
    module: str
    scope: str
    label: str
    line: int
    is_typing: bool


@dataclass(frozen=True)
class SynthPackage:
    sources: dict[str, str]
    mods: dict[str, ModSpec]
    edges: tuple[ExpectedEdge, ...]
    computed: tuple[ExpectedComputed, ...]


# (header_lines, indent, scope_qualname, import_kind)
CTX_SPECS: tuple[tuple[tuple[str, ...], str, str, Kind], ...] = (
    ((), "", "<module>", "eager"),
    (("class C:",), "    ", "C", "eager"),
    (("def fn():",), "    ", "fn", "lazy"),
    (("async def afn():",), "    ", "afn", "lazy"),
    (("class C:", "    def m(self):"), "        ", "C.m", "lazy"),
    (("def outer():", "    def inner():"), "        ", "outer.inner", "lazy"),
    (("if TYPE_CHECKING:",), "    ", "<module>", "typing"),
    (("if typing.TYPE_CHECKING:",), "    ", "<module>", "typing"),
    (("if TYPE_CHECKING:", "    pass", "else:"), "    ", "<module>", "eager"),
    (("def fn():", "    if TYPE_CHECKING:"), "        ", "fn", "typing"),
    (("def fn():", "    if TYPE_CHECKING:", "        pass", "    else:"), "        ", "fn", "lazy"),
    (("if TYPE_CHECKING:", "    def tfn():"), "        ", "tfn", "typing"),
    (("try:", "    pass", "finally:"), "    ", "<module>", "eager"),
    (("match x:", "    case 1:"), "        ", "<module>", "eager"),
)

EXTERNAL_MODS = ("json", "urllib", "urllib.parse", "urllib.request", "httpx", "ext", "ext.sub", "ext.bad", "app.ghost")
PARENT_EXTS = ("urllib", "ext")
PARENT_SYMS = ("parse", "request", "sub", "bad", "sym")

COMPUTED_CALLS: tuple[tuple[str, str], ...] = (
    ("importlib.import_module(dyn_name)", "import_module"),
    ("importlib.import_module('.rel', __package__)", "import_module"),
    ("__import__(dyn_name)", "__import__"),
    ("__import__('app', level=1)", "__import__"),
    ("__import__('app', globals(), locals(), (), 1)", "__import__"),
    ("__import__('app', *args)", "__import__"),
    ("__import__('app', **kw)", "__import__"),
    ("__import__('app', fromlist=names)", "__import__"),
    ("importlib.util.spec_from_file_location('x', p)", "spec_from_file_location"),
)


def _mod_spec(path: str) -> ModSpec:
    parts = path.removesuffix(".py").split("/")
    is_pkg = parts[-1] == "__init__"
    mod_parts = parts[:-1] if is_pkg else parts
    name = ".".join(mod_parts)
    return ModSpec(name=name, path=path, is_package=is_pkg, package=name if is_pkg else ".".join(mod_parts[:-1]))


def _ref_resolve_relative(package: str, level: int, tail: str) -> str:
    """Pure-Python relative-import resolution (independent of importlib)."""
    parts = package.split(".")
    base = parts[: len(parts) - (level - 1)]
    return ".".join((*base, *tail.split("."))) if tail else ".".join(base)


def _direct_children(base: str, mod_names: list[str]) -> list[str]:
    prefix = base + "."
    return [m.removeprefix(prefix) for m in mod_names if m.startswith(prefix) and "." not in m.removeprefix(prefix)]


@st.composite
def synth_packages(draw: st.DrawFn) -> SynthPackage:
    """Generate a valid multi-module Python package with exact expected edges and computed imports."""
    candidates = [
        "app/a.py",
        "app/b.py",
        "app/my__init__.py",
        "app/sub/__init__.py",
        "app/sub/x.py",
        "app/sub/y.py",
        "app/sub/deep/__init__.py",
        "app/sub/deep/z.py",
        "other/__init__.py",
        "other/m.py",
    ]
    picked = draw(st.lists(st.sampled_from(candidates), min_size=2, max_size=len(candidates), unique=True))
    paths = {"app/__init__.py", *picked}
    for p in list(paths):
        parts = p.split("/")
        for depth in range(1, len(parts) - 1):
            paths.add("/".join((*parts[:depth], "__init__.py")))

    mods = {spec.name: spec for spec in (_mod_spec(p) for p in sorted(paths))}
    mod_names = sorted(mods)
    mod_set = set(mod_names)
    sources: dict[str, str] = {}
    all_edges: list[ExpectedEdge] = []
    all_computed: list[ExpectedComputed] = []

    def add_take(mod_name: str, scope: str, base: str, sym: str, kind: Kind, line: int) -> None:
        if f"{base}.{sym}" in mod_set:
            all_edges.append(ExpectedEdge(mod_name, scope, f"{base}.{sym}", None, kind, line))
        else:
            all_edges.append(ExpectedEdge(mod_name, scope, base, sym, kind, line))

    for mod_name in mod_names:
        spec = mods[mod_name]
        lines: list[str] = []
        pkg_parts = spec.package.split(".") if spec.package else []

        for _ in range(draw(st.integers(min_value=0, max_value=5))):
            headers, indent, scope, ctx_kind = draw(st.sampled_from(CTX_SPECS))
            stmt_kind = draw(
                st.sampled_from(
                    [
                        "abs_import",
                        "self_import",
                        "abs_from",
                        "ext_from",
                        "star_import",
                        "rel_from",
                        "dyn_literal",
                        "computed",
                    ]
                )
            )
            line = len(lines) + len(headers) + 1
            is_typing = ctx_kind == "typing"

            if stmt_kind == "abs_import":
                target = draw(st.sampled_from((*mod_names, *EXTERNAL_MODS)))
                stmt = f"import {target} as _al" if draw(st.booleans()) else f"import {target}"
                all_edges.append(ExpectedEdge(mod_name, scope, target, None, ctx_kind, line))
            elif stmt_kind == "self_import":
                stmt = f"import {mod_name}"
                all_edges.append(ExpectedEdge(mod_name, scope, mod_name, None, ctx_kind, line))
            elif stmt_kind == "abs_from":
                base = draw(st.sampled_from(mod_names))
                sym = draw(st.sampled_from([*_direct_children(base, mod_names), "sym"]))
                stmt = f"from {base} import {sym}"
                add_take(mod_name, scope, base, sym, ctx_kind, line)
            elif stmt_kind == "ext_from":
                base = draw(st.sampled_from(PARENT_EXTS))
                sym = draw(st.sampled_from(PARENT_SYMS))
                stmt = f"from {base} import {sym}"
                add_take(mod_name, scope, base, sym, ctx_kind, line)
            elif stmt_kind == "star_import":
                # Star imports are module-level in Python; keep context at module scope (eager or typing).
                headers, indent, scope, ctx_kind = draw(st.sampled_from((CTX_SPECS[0], CTX_SPECS[6])))
                line = len(lines) + len(headers) + 1
                base = draw(st.sampled_from(PARENT_EXTS))
                stmt = f"from {base} import *"
                add_take(mod_name, scope, base, "*", ctx_kind, line)
            elif stmt_kind == "rel_from" and pkg_parts:
                level = draw(st.integers(min_value=1, max_value=len(pkg_parts)))
                base_root = _ref_resolve_relative(spec.package, level, "")
                children = _direct_children(base_root, mod_names)
                tail = draw(st.sampled_from(children)) if (children and draw(st.booleans())) else ""
                base = _ref_resolve_relative(spec.package, level, tail)
                sym = draw(st.sampled_from([*_direct_children(base, mod_names), "sym"]))
                stmt = f"from {'.' * level}{tail} import {sym}"
                add_take(mod_name, scope, base, sym, ctx_kind, line)
            elif stmt_kind == "dyn_literal":
                dyn_kind: Kind = "typing" if is_typing else "dynamic"
                form = draw(st.sampled_from(["im", "dunder", "dunder_none", "dunder_kw_from", "dunder_pos_from"]))
                if form in ("im", "dunder", "dunder_none"):
                    target = draw(st.sampled_from((*mod_names, *EXTERNAL_MODS)))
                    stmt = {
                        "im": f"importlib.import_module({target!r})",
                        "dunder": f"__import__({target!r})",
                        "dunder_none": f"__import__({target!r}, fromlist=None)",
                    }[form]
                    all_edges.append(ExpectedEdge(mod_name, scope, target, None, dyn_kind, line))
                else:
                    base = draw(st.sampled_from((*mod_names, *PARENT_EXTS)))
                    sym = draw(st.sampled_from([*_direct_children(base, mod_names), "sym", "request"]))
                    stmt = (
                        f"__import__({base!r}, fromlist=({sym!r},))"
                        if form == "dunder_kw_from"
                        else f"__import__({base!r}, None, None, [{sym!r}])"
                    )
                    add_take(mod_name, scope, base, sym, dyn_kind, line)
            else:
                choice = draw(st.sampled_from([*COMPUTED_CALLS, ("rename", ""), ("identity", "")]))
                if choice[0] == "rename":
                    stmt = "from importlib import import_module as _im"
                    all_edges.append(ExpectedEdge(mod_name, scope, "importlib", "import_module", ctx_kind, line))
                    all_computed.append(ExpectedComputed(mod_name, scope, "import_module", line, is_typing))
                elif choice[0] == "identity":
                    stmt = "from importlib import import_module as import_module"
                    all_edges.append(ExpectedEdge(mod_name, scope, "importlib", "import_module", ctx_kind, line))
                else:
                    stmt, lbl = choice
                    all_computed.append(ExpectedComputed(mod_name, scope, lbl, line, is_typing))

            lines.extend((*headers, f"{indent}{stmt}"))

        sources[spec.path] = "\n".join(lines) + ("\n" if lines else "")

    return SynthPackage(sources=sources, mods=mods, edges=tuple(all_edges), computed=tuple(all_computed))


def _ref_match(pattern: str, module: str) -> bool:
    if pattern.endswith(".*"):
        base = pattern[:-2]
        return module == base or module.startswith(base + ".")
    return module == pattern


def _ref_covers(name: str, entries: tuple[str, ...]) -> bool:
    return any(name == e or name.startswith(e + ".") for e in entries)


def _ref_has_cycle(may_import: dict[str, list[str]]) -> bool:
    """Pure-Python 3-color DFS cycle detector on `may_import` (ignoring self-loops)."""
    color: dict[str, int] = {}

    def dfs(u: str) -> bool:
        color[u] = 1
        for v in may_import.get(u, ()):
            if v != u and (color.get(v, 0) == 1 or (color.get(v, 0) == 0 and dfs(v))):
                return True
        color[u] = 2
        return False

    return any(dfs(g) for g in may_import if color.get(g, 0) == 0)


def _ref_assign_group(module: str, groups: dict[str, list[str]]) -> tuple[str | None, set[str]]:
    best, tied = -1, set()
    for g, patterns in groups.items():
        for p in patterns:
            if _ref_match(p, module):
                rank = p.count(".") if p.endswith(".*") else 10**9
                if rank > best:
                    best, tied = rank, {g}
                elif rank == best:
                    tied.add(g)
    return (next(iter(tied)) if len(tied) == 1 else None), tied


def _ref_imports_oracle(
    pkg: SynthPackage,
    *,
    within: tuple[str, ...],
    exclude: tuple[str, ...],
    forbid: tuple[str, ...],
    only: tuple[str, ...] | None,
    stdlib: bool,
    kinds: frozenset[Kind],
    audit_computed: bool,
) -> tuple[set[str], dict[str, int], dict[str, int]]:
    selected = {
        m
        for m in pkg.mods
        if (not within or any(_ref_match(p, m) for p in within)) and not any(_ref_match(p, m) for p in exclude)
    }
    entries = forbid + (only or ())
    edge_found: dict[str, int] = {}
    for e in pkg.edges:
        if e.kind not in kinds or e.module not in selected:
            continue
        name = (
            f"{e.target}.{e.name}"
            if e.name is not None and any(x.startswith(e.target + ".") for x in entries)
            else e.target
        )
        star = e.name == "*" and any(x.startswith(e.target + ".") for x in forbid)
        ok = (
            not star
            and not _ref_covers(name, forbid)
            and (only is None or _ref_covers(name, only) or (stdlib and name.split(".")[0] in sys.stdlib_module_names))
        )
        if not ok:
            edge_found[f"{e.module} -> {name}"] = 1
    comp_found: dict[str, int] = {}
    if audit_computed:
        for c in pkg.computed:
            if c.module in selected and (not c.is_typing or "typing" in kinds):
                key = f"{c.module}::{c.scope}[{c.label}]"
                comp_found[key] = comp_found.get(key, 0) + 1
    return selected, edge_found, comp_found


def _ref_layers_oracle(
    pkg: SynthPackage,
    groups: dict[str, list[str]],
    may_import: dict[str, list[str]],
    kinds: frozenset[Kind],
) -> tuple[set[str], set[str], dict[str, int], dict[str, int], bool]:
    roots = {m.split(".")[0] for m in pkg.mods}
    ungrouped: set[str] = set()
    decls = {p for ps in groups.values() for p in ps if not any(_ref_match(p, m) for m in pkg.mods)}
    for g, deps in may_import.items():
        decls.update({g, *deps} - set(groups))
    for m in pkg.mods:
        grp, tied = _ref_assign_group(m, groups)
        if len(tied) > 1:
            decls.add(m)
        elif grp is None:
            ungrouped.add(m)
    violations: dict[str, int] = {}
    for e in pkg.edges:
        if e.kind not in kinds or e.target.split(".")[0] not in roots or e.target == e.module:
            continue
        src_grp, _ = _ref_assign_group(e.module, groups)
        if src_grp is None:
            continue
        dst_grp, dst_tied = _ref_assign_group(e.target, groups)
        key = f"{e.module} -> {e.target}"
        if dst_grp is None:
            if not dst_tied:
                ungrouped.add(key)
        elif dst_grp != src_grp and dst_grp not in may_import.get(src_grp, ()):
            violations[key] = 1
    comp_found: dict[str, int] = {}
    for c in pkg.computed:
        if not c.is_typing or "typing" in kinds:
            key = f"{c.module}::{c.scope}[{c.label}]"
            comp_found[key] = comp_found.get(key, 0) + 1
    return ungrouped, decls, violations, comp_found, _ref_has_cycle(may_import)


# ---------------------------------------------------------------------------
# Property 1: Tree parsing, edge classification, relative resolution, Tree.load
# ---------------------------------------------------------------------------


@FAST
@given(pkg=synth_packages())
def test_tree_edges_and_computed_imports_match_reference_oracle(pkg: SynthPackage) -> None:
    tree = Tree.from_sources(pkg.sources)
    assert tree.modules == set(pkg.mods)
    assert tree._problems == ()

    for kinds in (
        RUNTIME,
        ALL,
        frozenset[Kind]({"eager"}),
        frozenset[Kind]({"lazy"}),
        frozenset[Kind]({"typing"}),
        frozenset[Kind]({"dynamic"}),
    ):
        actual = Counter((e.module, e.scope, e.target, e.name, e.kind, e.line) for e in tree.edges(kinds))
        expected = Counter((e.module, e.scope, e.target, e.name, e.kind, e.line) for e in pkg.edges if e.kind in kinds)
        assert actual == expected

    actual_comp = Counter((h.module, h.scope, h.label, h.line) for h in tree.hits(COMPUTED_IMPORT))
    expected_comp = Counter((c.module, c.scope, c.label, c.line) for c in pkg.computed)
    assert actual_comp == expected_comp


@settings(max_examples=20, deadline=None)
@given(pkg=synth_packages())
def test_tree_load_from_disk_matches_from_sources(pkg: SynthPackage) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel_path, text in pkg.sources.items():
            full = root / "src" / rel_path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text, encoding="utf-8")
        pkg_dirs = sorted({root / "src" / p.split("/")[0] for p in pkg.sources})
        loaded = Tree.load(*pkg_dirs, repo=root / "src")
        in_mem = Tree.from_sources(pkg.sources)
        assert loaded.modules == in_mem.modules
        assert loaded.edges(ALL) == in_mem.edges(ALL)
        assert loaded.hits(COMPUTED_IMPORT) == in_mem.hits(COMPUTED_IMPORT)
        assert loaded.lines() == in_mem.lines()


@FAST
@given(pkg=synth_packages(), as_bytes=st.booleans())
def test_tree_from_files_matches_from_sources(pkg: SynthPackage, as_bytes: bool) -> None:
    """`Tree(files)` is a supported entry point: the same triples give the same tree as `from_sources`."""
    files = [
        (m.name, m.path, pkg.sources[m.path].encode() if as_bytes else pkg.sources[m.path]) for m in pkg.mods.values()
    ]
    built, in_mem = Tree(files), Tree.from_sources(pkg.sources)
    assert built.modules == in_mem.modules
    assert built.edges(ALL) == in_mem.edges(ALL)
    assert built.hits(COMPUTED_IMPORT) == in_mem.hits(COMPUTED_IMPORT)
    assert built.lines() == in_mem.lines()


@FAST
@given(pkg=synth_packages())
def test_a_windows_path_marks_a_package_as_a_posix_path_does(pkg: SynthPackage) -> None:
    """`str(path)` on Windows separates with `\\`; a package's relative imports must resolve the same either way."""
    files = [(m.name, m.path.replace("/", "\\"), pkg.sources[m.path]) for m in pkg.mods.values()]
    built, in_mem = Tree(files), Tree.from_sources(pkg.sources)

    def shape(tree: Tree) -> Counter[tuple[str, str, str, str | None, str, int]]:
        return Counter((e.module, e.scope, e.target, e.name, e.kind, e.line) for e in tree.edges(ALL))

    assert shape(built) == shape(in_mem)
    assert [p.kind for p in built._problems] == [p.kind for p in in_mem._problems]


CODECS = ("utf-8", "latin-1", "utf-16", "idna", "unicode_escape", "hex", "base64", "rot_13", "zlib", "uu", "bogus")


@FAST
@given(codec=st.sampled_from(CODECS), body=st.binary(max_size=8), cookie_line=st.sampled_from([0, 1]))
def test_any_coding_cookie_is_read_or_unparsable_never_raised(codec: str, body: bytes, cookie_line: int) -> None:
    """Bytes are untrusted input: whatever codec a PEP 263 cookie names, the module parses or is UNPARSABLE."""
    raw = b"#!/usr/bin/env python\n" * cookie_line + f"# coding: {codec}\n".encode() + body + b"\nx = 1\n"
    tree = Tree([("m", "m.py", raw)])
    assert tree.modules == {"m"}
    assert {p.kind for p in tree._problems} <= {"UNPARSABLE"}


# ---------------------------------------------------------------------------
# Property 2: imports() differential oracle
# ---------------------------------------------------------------------------


@FAST
@given(
    pkg=synth_packages(),
    mode=st.sampled_from(["forbid", "only", "both"]),
    forbid_choices=st.lists(
        st.sampled_from(["app.sub", "app.sub.deep", "urllib.request", "ext.bad", "httpx", "json"]),
        min_size=1,
        max_size=3,
        unique=True,
    ),
    only_choices=st.lists(
        st.sampled_from(["app", "app.sub", "urllib.parse", "ext.sub", "other"]),
        min_size=0,
        max_size=3,
        unique=True,
    ),
    stdlib=st.booleans(),
    kinds=st.sampled_from([RUNTIME, ALL, frozenset[Kind]({"eager"})]),
    use_exclude=st.booleans(),
    pass_unresolved=st.booleans(),
)
def test_imports_rule_matches_reference_oracle(
    pkg: SynthPackage,
    mode: str,
    forbid_choices: list[str],
    only_choices: list[str],
    stdlib: bool,
    kinds: frozenset[Kind],
    use_exclude: bool,
    pass_unresolved: bool,
) -> None:
    tree = Tree.from_sources(pkg.sources)
    within = ("app.*",)
    exclude = ("app.sub.*",) if (use_exclude and any(_ref_match("app.sub.*", m) for m in pkg.mods)) else ()
    forbid = tuple(forbid_choices) if mode in ("forbid", "both") else ()
    only = tuple(only_choices) if mode in ("only", "both") else None
    unresolved = Allow() if pass_unresolved else None

    def run(*, allow: Allow = Allow(), unres: Allow | None = unresolved) -> Report:
        return imports(
            tree,
            rule="imp",
            within=within,
            exclude=exclude,
            forbid=forbid,
            only=only,
            stdlib=stdlib,
            kinds=kinds,
            allow=allow,
            unresolved=unres,
            fix="fix import",
        )

    report = run()
    audit_computed = only is not None or unresolved is not None
    selected, edge_found, comp_found = _ref_imports_oracle(
        pkg,
        within=within,
        exclude=exclude,
        forbid=forbid,
        only=only,
        stdlib=stdlib,
        kinds=kinds,
        audit_computed=audit_computed,
    )
    assert report.examined == len(selected)
    assert dict(report.found) == {**edge_found, **comp_found}
    assert report.keys("NEW") == set(edge_found) | set(comp_found)
    assert [KINDS.index(f.kind) for f in report.findings] == sorted(KINDS.index(f.kind) for f in report.findings)
    assert all(f.where.strip() and f.detail.strip() and f.fix.strip() for f in report.findings)

    if selected:
        allow_edges = Allow(
            pin=sum(edge_found.values()),
            entries={k: Exempt("tolerated", count=n) for k, n in edge_found.items()},
        )
        allow_comp = (
            Allow(pin=sum(comp_found.values()), entries={k: Exempt("audited", count=n) for k, n in comp_found.items()})
            if audit_computed
            else None
        )
        run(allow=allow_edges, unres=allow_comp).check()


# ---------------------------------------------------------------------------
# Property 3: layers() differential oracle (DAGs, cycles, specificity, order)
# ---------------------------------------------------------------------------


@st.composite
def layer_scenarios(
    draw: st.DrawFn,
) -> tuple[SynthPackage, dict[str, list[str]], dict[str, list[str]], frozenset[Kind]]:
    pkg = draw(synth_packages())
    mod_list = sorted(pkg.mods)
    n_layers = draw(st.integers(min_value=2, max_value=min(4, len(mod_list))))
    active = [f"g{i}" for i in range(n_layers)]
    groups: dict[str, list[str]] = {g: [] for g in active}

    patterns = [
        f"{sub}.*" for sub in ("app", "app.sub", "app.sub.deep", "other") if sub in pkg.mods and draw(st.booleans())
    ]
    for m in mod_list:
        covered = any(_ref_match(p, m) for p in patterns)
        if (not covered and draw(st.integers(min_value=0, max_value=7)) != 0) or (covered and draw(st.booleans())):
            patterns.append(m)

    for i, pat in enumerate(dict.fromkeys(patterns)):
        groups[active[i] if i < len(active) else draw(st.sampled_from(active))].append(pat)

    groups = {g: ps for g, ps in groups.items() if ps} or {"g0": [mod_list[0]]}
    declared = sorted(groups)
    may_import: dict[str, list[str]] = {}
    shape = draw(st.sampled_from(["dag", "cycle", "random"]))
    if shape == "dag":
        order = draw(st.permutations(declared))
        for i, g in enumerate(order):
            later = list(order[i + 1 :])
            deps = draw(st.lists(st.sampled_from(later), unique=True)) if later else []
            if draw(st.booleans()):
                deps.append(g)
            may_import[g] = deps
    elif shape == "cycle" and len(declared) >= 2:
        k = draw(st.integers(min_value=2, max_value=len(declared)))
        ring = draw(st.permutations(declared))[:k]
        may_import = {g: [] for g in declared}
        for i, g in enumerate(ring):
            may_import[g].append(ring[(i + 1) % k])
    else:
        may_import = {g: draw(st.lists(st.sampled_from(declared), unique=True)) for g in declared}

    if len(declared) >= 2 and draw(st.integers(min_value=0, max_value=5)) == 0:
        pat = groups[declared[0]][0]
        if pat not in groups[declared[1]]:
            groups[declared[1]].append(pat)
    if draw(st.integers(min_value=0, max_value=6)) == 0:
        groups["ghost"] = ["app.nowhere.*"]
    if draw(st.integers(min_value=0, max_value=6)) == 0:
        may_import[declared[0]] = [*may_import[declared[0]], "undeclared_grp"]

    return pkg, groups, may_import, draw(st.sampled_from([RUNTIME, ALL]))


@FAST
@given(scenario=layer_scenarios(), perm_seed=st.integers(min_value=0, max_value=10_000))
def test_layers_rule_matches_reference_oracle_and_is_order_independent(
    scenario: tuple[SynthPackage, dict[str, list[str]], dict[str, list[str]], frozenset[Kind]],
    perm_seed: int,
) -> None:
    pkg, groups, may_import, kinds = scenario
    tree = Tree.from_sources(pkg.sources)
    report = layers(tree, rule="layers", groups=groups, may_import=may_import, kinds=kinds)

    ungrouped, decls, violations, comp_found, has_cycle = _ref_layers_oracle(pkg, groups, may_import, kinds)

    assert report.examined == len(pkg.mods)
    assert Counter(f.key for f in report.findings if f.kind == "UNGROUPED") == Counter(ungrouped)
    assert report.keys("DECLARATION") == decls
    assert dict(report.found) == {**violations, **comp_found}
    assert report.keys("NEW") == set(violations) | set(comp_found)
    assert bool(report.keys("CYCLE")) == has_cycle
    assert [KINDS.index(f.kind) for f in report.findings] == sorted(KINDS.index(f.kind) for f in report.findings)
    assert all(f.where.strip() and f.detail.strip() and f.fix.strip() for f in report.findings)

    if has_cycle:
        cycle_keys = report.keys("CYCLE")
        assert len(cycle_keys) == 1
        nodes = next(iter(cycle_keys)).split(" -> ")
        assert len(nodes) >= 3 and nodes[0] == nodes[-1], nodes
        for u, v in zip(nodes, nodes[1:], strict=False):
            assert u != v and v in may_import.get(u, ()), f"invalid cycle edge {u} -> {v} in {may_import}"

    if not has_cycle and not ungrouped and not decls:
        layers(
            tree,
            rule="layers",
            groups=groups,
            may_import=may_import,
            kinds=kinds,
            allow=Allow(
                pin=sum(violations.values()), entries={k: Exempt("debt", count=n) for k, n in violations.items()}
            ),
            unresolved=Allow(
                pin=sum(comp_found.values()), entries={k: Exempt("audited", count=n) for k, n in comp_found.items()}
            ),
        ).check()

    # Order independence: rotating/reversing sources, groups, and may_import produces byte-identical render().
    src_items = list(pkg.sources.items())
    shift = perm_seed % len(src_items)
    other = layers(
        Tree.from_sources(dict(reversed(src_items[shift:] + src_items[:shift]))),
        rule="layers",
        groups=dict(reversed(list(groups.items()))),
        may_import={g: list(reversed(ds)) for g, ds in reversed(list(may_import.items()))},
        kinds=kinds,
    )
    assert other.render() == report.render()


# ---------------------------------------------------------------------------
# Property 4: Allow / Door / Exempt / Report shrink-only ledger algebra
# ---------------------------------------------------------------------------

LEDGER_KEYS = st.sampled_from(["k0", "k1", "k2", "k3", "k4", "k5"])


def _ref_ledger_kinds(found: dict[str, int], allow: Allow, doors: dict[str, Any]) -> Counter[tuple[str, str]]:
    pop = {k: n for k, n in found.items() if n}
    out: Counter[tuple[str, str]] = Counter()
    total = 0
    for k, entry in allow.entries.items():
        if not isinstance(entry, Exempt):
            out[("DECLARATION", k)] += 1
            continue
        total += entry.count
        if entry.count < 1:
            out[("DECLARATION", k)] += 1
        if not entry.why.strip():
            out[("BLANK_WHY", k)] += 1
    if allow.pin != total:
        out[("PIN", f"pin {allow.pin}")] += 1
    for k, door in doors.items():
        if not isinstance(door, Door):
            out[("DECLARATION", k)] += 1
            continue
        if k in allow.entries:
            out[("DECLARATION", k)] += 1
        if door.count < 1:
            out[("DECLARATION", k)] += 1
    for k in set(pop) | set(allow.entries) | set(doors):
        n, e, d = pop.get(k, 0), allow.entries.get(k), doors.get(k)
        if isinstance(d, Door):
            kind = "MISSING_DOOR" if n == 0 else ("COUNT_UP" if n > d.count else ("COUNT_DOWN" if n < d.count else ""))
        elif isinstance(e, Exempt):
            kind = "VANISHED" if n == 0 else ("COUNT_UP" if n > e.count else ("COUNT_DOWN" if n < e.count else ""))
        else:
            kind = "NEW" if (e is None and d is None and n) else ""
        if kind:
            out[(kind, k)] += 1
    return out


@FAST
@given(
    found=st.dictionaries(LEDGER_KEYS, st.integers(min_value=0, max_value=4)),
    exempt_specs=st.dictionaries(
        LEDGER_KEYS,
        st.one_of(
            st.tuples(st.sampled_from(["valid reason", "", "   "]), st.integers(min_value=0, max_value=4)),
            st.just("wrong_type"),
        ),
    ),
    door_specs=st.dictionaries(LEDGER_KEYS, st.one_of(st.integers(min_value=0, max_value=4), st.just("wrong_type"))),
    pin_delta=st.integers(min_value=-2, max_value=2),
)
def test_ledger_algebra_matches_reference_oracle(
    found: dict[str, int],
    exempt_specs: dict[str, Any],
    door_specs: dict[str, Any],
    pin_delta: int,
) -> None:
    entries: dict[str, Any] = {}
    valid_sum = 0
    for k, spec in exempt_specs.items():
        if spec == "wrong_type":
            entries[k] = Door()
        else:
            why, cnt = spec
            entries[k] = Exempt(why, count=cnt)
            valid_sum += cnt
    doors: dict[str, Any] = {k: (Exempt("x") if v == "wrong_type" else Door(count=v)) for k, v in door_specs.items()}
    allow = Allow(pin=valid_sum + pin_delta, entries=entries)
    report = allow.check(found, rule="alg", fix="fix it", doors=doors)

    assert Counter((f.kind, f.key) for f in report.findings) == _ref_ledger_kinds(found, allow, doors)
    assert [KINDS.index(f.kind) for f in report.findings] == sorted(KINDS.index(f.kind) for f in report.findings)
    assert all(f.where.strip() and f.detail.strip() and f.fix.strip() for f in report.findings)

    if report.findings:
        try:
            report.check()
        except AssertionError as exc:
            assert str(exc) == report.render()
        else:
            raise AssertionError("Report.check() did not raise despite findings")
    else:
        report.check()


@FAST
@given(
    exempt_counts=st.dictionaries(st.sampled_from(["e0", "e1", "e2"]), st.integers(min_value=1, max_value=4)),
    door_counts=st.dictionaries(st.sampled_from(["d0", "d1"]), st.integers(min_value=1, max_value=4)),
    pin_shift=st.integers(min_value=1, max_value=5),
)
def test_ledger_shrink_only_perturbation_laws(
    exempt_counts: dict[str, int],
    door_counts: dict[str, int],
    pin_shift: int,
) -> None:
    """From any clean ledger state, every single-step drift fails with the exact expected kind."""
    found = {**exempt_counts, **door_counts}
    allow = Allow(
        pin=sum(exempt_counts.values()),
        entries={k: Exempt("legitimate debt", count=c) for k, c in exempt_counts.items()},
    )
    doors = {k: Door(count=c) for k, c in door_counts.items()}

    allow.check(found, rule="r", fix="fix", doors=doors).check()
    assert allow.check({**found, "unlisted": 1}, rule="r", fix="fix", doors=doors).keys("NEW") == {"unlisted"}
    assert (
        len(
            Allow(pin=allow.pin + pin_shift, entries=allow.entries)
            .check(found, rule="r", fix="fix", doors=doors)
            .keys("PIN")
        )
        == 1
    )

    for k, c in exempt_counts.items():
        without = {x: n for x, n in found.items() if x != k}
        assert allow.check({**found, k: c + 1}, rule="r", fix="fix", doors=doors).keys("COUNT_UP") == {k}
        assert allow.check(without, rule="r", fix="fix", doors=doors).keys("VANISHED") == {k}
        if c > 1:
            assert allow.check({**found, k: c - 1}, rule="r", fix="fix", doors=doors).keys("COUNT_DOWN") == {k}
        shrunk = Allow(pin=allow.pin - c, entries={x: e for x, e in allow.entries.items() if x != k})
        shrunk.check(without, rule="r", fix="fix", doors=doors).check()

    for k, c in door_counts.items():
        assert allow.check({**found, k: c + 1}, rule="r", fix="fix", doors=doors).keys("COUNT_UP") == {k}
        assert allow.check({x: n for x, n in found.items() if x != k}, rule="r", fix="fix", doors=doors).keys(
            "MISSING_DOOR"
        ) == {k}
        if c > 1:
            assert allow.check({**found, k: c - 1}, rule="r", fix="fix", doors=doors).keys("COUNT_DOWN") == {k}


@FAST
@given(
    door_counts=st.dictionaries(st.sampled_from(["d0", "d1", "d2"]), st.integers(min_value=1, max_value=4), min_size=1),
    data=st.data(),
)
def test_missing_door_fix_names_a_location_not_a_cause(door_counts: dict[str, int], data: st.DataObject) -> None:
    """A door found 0 times may have moved or never existed; the fix offers both edits and no verdict."""
    gone = data.draw(st.sampled_from(sorted(door_counts)))
    found = {k: c for k, c in door_counts.items() if k != gone}
    doors = {k: Door(count=c) for k, c in door_counts.items()}
    (missing,) = Allow().check(found, rule="r", fix="fix", doors=doors).findings
    assert missing.kind == "MISSING_DOOR" and missing.key == gone
    assert "vacuous" not in missing.fix
    assert "if the owner moved" in missing.fix and "create it" in missing.fix


ILL_TYPED = st.one_of(
    st.none(),
    st.booleans(),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=2),
    st.binary(max_size=2),
    st.lists(st.integers(), max_size=1),
)


def _ill_typed(value: Any, kind: type) -> bool:
    """`bool` is an `int` to Python, but a pin or count of True is a typo, not a number."""
    return not isinstance(value, kind) or isinstance(value, bool)


@FAST
@given(
    found=st.dictionaries(LEDGER_KEYS, st.integers(min_value=0, max_value=4)),
    whys=st.dictionaries(LEDGER_KEYS, st.one_of(st.just("a reason"), st.just(" "), ILL_TYPED)),
    counts=st.dictionaries(LEDGER_KEYS, st.one_of(st.integers(min_value=1, max_value=3), ILL_TYPED)),
    door_counts=st.dictionaries(LEDGER_KEYS, st.one_of(st.integers(min_value=1, max_value=3), ILL_TYPED)),
    pin=st.one_of(st.integers(min_value=0, max_value=6), ILL_TYPED),
)
def test_a_malformed_declaration_is_a_finding_not_an_exception(
    found: dict[str, int], whys: dict[str, Any], counts: dict[str, Any], door_counts: dict[str, Any], pin: Any
) -> None:
    """Every wrongly typed field is a DECLARATION at its key; the check never raises; well-typed counts that sum
    to a well-typed pin give no PIN finding whatever else is wrong; and an ill-typed count suspends PIN and is held
    against nothing."""
    entries = {k: Exempt(whys.get(k, "a reason"), count=counts.get(k, 1)) for k in {*whys, *counts}}
    doors = {k: Door(count=c) for k, c in door_counts.items() if k not in entries}
    report = Allow(pin=pin, entries=entries).check(found, rule="r", fix="fix", doors=doors)

    ill = {k for k, e in entries.items() if _ill_typed(e.why, str) or _ill_typed(e.count, int)}
    ill |= {k for k, d in doors.items() if _ill_typed(d.count, int)}
    ill |= {"pin"} if _ill_typed(pin, int) else set()
    assert ill <= report.keys("DECLARATION")
    assert all(f.where.strip() and f.detail.strip() and f.fix.strip() for f in report.findings)
    uncounted = {k for k, e in entries.items() if _ill_typed(e.count, int)}
    uncounted |= {k for k, d in doors.items() if _ill_typed(d.count, int)}
    if not _ill_typed(pin, int) and not uncounted & entries.keys():
        assert bool(report.keys("PIN")) == (pin != sum(e.count for e in entries.values()))
    elif not _ill_typed(pin, int):  # an ill-typed count leaves no sum to hold the pin to
        assert not report.keys("PIN")
    held = {f.key for f in report.findings if f.kind in {"NEW", "COUNT_UP", "COUNT_DOWN", "VANISHED", "MISSING_DOOR"}}
    assert not uncounted & held, "an entry whose count is not an int is held against nothing"
    assert report.render().count("\n") == 4 * len(report.findings)


NOT_A_MAPPING = st.one_of(
    st.integers(), st.text(max_size=2), st.lists(st.builds(Exempt, st.just("x")), max_size=2), st.just(frozenset())
)


@pytest.mark.xfail(strict=True, reason="a non-mapping entries= or doors= raises whatever dict() or .items() raises")
@FAST
@given(bad=st.one_of(st.none(), NOT_A_MAPPING), doors=st.booleans())
def test_a_declaration_that_is_not_a_mapping_raises_a_type_error_naming_it(bad: Any, doors: bool) -> None:
    """Field types are findings (N4); the container itself is an argument, and its error says which one."""
    if doors and bad is None:  # doors=None is the default: no doors
        Allow().check({"k": 1}, rule="r", fix="fix", doors=bad)
        return
    with pytest.raises(TypeError, match="doors" if doors else "entries"):
        if doors:
            Allow().check({"k": 1}, rule="r", fix="fix", doors=bad)
        else:
            Allow(entries=bad).check({"k": 1}, rule="r", fix="fix")


PIN_EDIT = re.compile(r"pin (-?\d+) -> (-?\d+)")
COUNT_EDIT = re.compile(r"count (\d+) -> (\d+)")
DECLARE = re.compile(r"declare Exempt\(why=\.\.\.(?:, count=(\d+))?\)")


def _follow(allow: Allow, finding: Finding) -> Allow:
    """The allowlist a reader gets by making exactly the edits `finding.fix` names, and no other."""
    entries = dict(allow.entries)
    if finding.kind == "NEW":
        declared = DECLARE.search(finding.fix)
        assert declared, finding.fix
        entries[finding.key] = Exempt("legitimate debt", count=int(declared.group(1) or 1))
    elif finding.kind == "VANISHED":
        del entries[finding.key]
    else:
        edit = COUNT_EDIT.search(finding.fix)
        assert finding.kind in {"COUNT_UP", "COUNT_DOWN"} and edit, finding
        old, new = map(int, edit.groups())
        assert old == entries[finding.key].count
        entries[finding.key] = Exempt(entries[finding.key].why, count=new)
    pin = PIN_EDIT.search(finding.fix)
    assert pin, finding.fix
    old, new = map(int, pin.groups())
    assert old == allow.pin
    return Allow(pin=new, entries=entries)


@FAST
@given(
    exempt_counts=st.dictionaries(st.sampled_from(["e0", "e1", "e2"]), st.integers(min_value=1, max_value=4)),
    data=st.data(),
)
def test_following_a_ledger_fix_literally_clears_it(exempt_counts: dict[str, int], data: st.DataObject) -> None:
    """From a clean ledger, one drift gives one finding; making exactly the edits its fix names is clean again."""
    allow = Allow(
        pin=sum(exempt_counts.values()),
        entries={k: Exempt("legitimate debt", count=c) for k, c in exempt_counts.items()},
    )
    found = dict(exempt_counts)
    key = data.draw(st.sampled_from([*sorted(exempt_counts), "new"]))
    found[key] = data.draw(st.integers(min_value=0, max_value=5).filter(lambda n: n != found.get(key, 0)))

    (finding,) = allow.check(found, rule="r", fix="fix").findings
    assert finding.key == key
    _follow(allow, finding).check(found, rule="r", fix="fix").check()


# ---------------------------------------------------------------------------
# Property 5: Matchers (call_to, ref_to, literal, literal_text, custom) & sites()
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExpectedHit:
    scope: str
    label: str
    line: int


@dataclass(frozen=True)
class Snippet:
    lines: tuple[str, ...]
    calls: tuple[tuple[str, int], ...] = ()
    refs: tuple[tuple[str, int], ...] = ()
    lits: tuple[tuple[str, int], ...] = ()
    empties: tuple[tuple[str, int], ...] = ()
    outer: tuple[tuple[str, int], ...] = ()


SNIPPETS: tuple[Snippet, ...] = (
    Snippet(("target()",), calls=(("target", 0),), refs=(("target", 0),), outer=(("call", 0),)),
    Snippet(("obj.target()",), calls=(("target", 0),), refs=(("target", 0),), outer=(("call", 0),)),
    Snippet(("import ext as y", "y.target()"), calls=(("target", 1),), refs=(("target", 1),), outer=(("call", 1),)),
    Snippet(
        ("target() + obj.target()",),
        calls=(("target", 0), ("target", 0)),
        refs=(("target", 0), ("target", 0)),
        outer=(("call", 0), ("call", 0)),
    ),
    Snippet(
        ("target(helper(target()))",),
        calls=(("target", 0), ("helper", 0), ("target", 0)),
        refs=(("target", 0), ("helper", 0), ("target", 0)),
        outer=(("call", 0),),
    ),
    Snippet(("from pkg import target as aliased",), calls=(("target", 0),), refs=(("target", 0),)),
    Snippet(("from pkg import target as target",), refs=(("target", 0),)),
    Snippet(("from pkg import target",), refs=(("target", 0),)),
    Snippet(("import pkg.target as t",), calls=(("target", 0),), refs=(("target", 0),)),
    Snippet(("import pkg.target as target",), refs=(("target", 0),)),
    Snippet(("_ = target",), refs=(("target", 0),)),
    Snippet(
        ("_ = helper(target).target",),
        calls=(("helper", 0),),
        refs=(("helper", 0), ("target", 0), ("target", 0)),
        outer=(("call", 0),),
    ),
    Snippet(('_ = "has needle here"',), lits=(("lit", 0),)),
    Snippet(('_ = f"needle {x} needle"',), lits=(("lit", 0),)),
    Snippet(('_ = ""',), empties=(("empty", 0),)),
    Snippet(('_ = f"{x}"',), empties=(("empty", 0),)),
    Snippet(('_ = b"needle", 42, None',)),
    Snippet(("# needle target() helper()", "pass")),
)

SCOPE_WRAPPERS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("<module>", (), ""),
    ("C", ("class C:",), "    "),
    ("fn", ("def fn():",), "    "),
    ("afn", ("async def afn():",), "    "),
    ("C.m", ("class C:", "    def m(self):"), "        "),
    ("outer.inner", ("def outer():", "    def inner():"), "        "),
)


@st.composite
def matcher_modules(
    draw: st.DrawFn,
) -> tuple[str, list[ExpectedHit], list[ExpectedHit], list[ExpectedHit], list[ExpectedHit], list[ExpectedHit]]:
    lines: list[str] = ['"""needle docstring target()"""'] if draw(st.booleans()) else []
    call_hits, ref_hits, lit_hits, empty_hits, outer_hits = [], [], [], [], []

    for _ in range(draw(st.integers(min_value=1, max_value=12))):
        scope, headers, indent = draw(st.sampled_from(SCOPE_WRAPPERS))
        base = len(lines) + len(headers) + 1
        kind = draw(st.sampled_from(["snippet", "snippet", "snippet", "docstring", "second_bare"]))

        if kind == "docstring" and scope != "<module>":
            body: tuple[str, ...] = ('"""needle in docstring"""', "pass")
        elif kind == "second_bare":
            if scope == "<module>":
                body = ('"needle bare"' if lines else '_ = "needle bare"',)
                lit_hits.append(ExpectedHit(scope, "lit", base))
            else:
                body = ('"""needle doc"""', '"needle bare"')
                lit_hits.append(ExpectedHit(scope, "lit", base + 1))
        else:
            snip = draw(st.sampled_from(SNIPPETS))
            body = snip.lines
            call_hits.extend(ExpectedHit(scope, lbl, base + off) for lbl, off in snip.calls)
            ref_hits.extend(ExpectedHit(scope, lbl, base + off) for lbl, off in snip.refs)
            lit_hits.extend(ExpectedHit(scope, lbl, base + off) for lbl, off in snip.lits)
            empty_hits.extend(ExpectedHit(scope, lbl, base + off) for lbl, off in snip.empties)
            outer_hits.extend(ExpectedHit(scope, lbl, base + off) for lbl, off in snip.outer)

        lines.extend((*headers, *(f"{indent}{b}" for b in body)))

    return "\n".join(lines) + "\n", call_hits, ref_hits, lit_hits, empty_hits, outer_hits


@FAST
@given(data=matcher_modules())
def test_matchers_and_sites_match_reference_oracle(
    data: tuple[str, list[ExpectedHit], list[ExpectedHit], list[ExpectedHit], list[ExpectedHit], list[ExpectedHit]],
) -> None:
    source, exp_calls, exp_refs, exp_lits, exp_empty, exp_outer = data
    tree = Tree.from_sources({"pkg/__init__.py": "", "pkg/m.py": source, "pkg/door.py": "target()\n"})
    assert tree._problems == ()

    def check_matcher(matcher: Any, expected: list[ExpectedHit]) -> None:
        hits = tree.hits(matcher, within=["pkg.m"])
        assert Counter((h.module, h.scope, h.label, h.line) for h in hits) == Counter(
            ("pkg.m", e.scope, e.label, e.line) for e in expected
        )
        assert dict(sites(tree, matcher, rule="s", fix="fix", per="scope", within=["pkg.m"]).found) == dict(
            Counter(f"pkg.m::{e.scope}[{e.label}]" for e in expected)
        )
        assert dict(sites(tree, matcher, rule="s", fix="fix", per="module", within=["pkg.m"]).found) == dict(
            Counter(f"pkg.m[{e.label}]" for e in expected)
        )

    check_matcher(call_to("target", "helper"), exp_calls)
    check_matcher(ref_to("target", "helper"), exp_refs)
    check_matcher(literal(r"needle", label="lit"), exp_lits)
    check_matcher(literal(r"^$", label="empty"), exp_empty)

    # Door + Allow + exclude integration through sites(): door module passes without pin, non-door needs Exempt.
    m_calls = Counter(f"pkg.m::{e.scope}[{e.label}]" for e in exp_calls)
    sites(
        tree,
        call_to("target", "helper"),
        rule="doors",
        fix="use door",
        doors={"pkg.door::<module>[target]": Door()},
        allow=Allow(pin=sum(m_calls.values()), entries={k: Exempt("debt", count=n) for k, n in m_calls.items()}),
    ).check()
    excl = sites(tree, call_to("target", "helper"), rule="excl", fix="", within=["pkg.*"], exclude=["pkg.door"])
    assert dict(excl.found) == dict(m_calls)

    # Custom matcher: plain function stops at outer match; Matcher(..., descend=True) descends.
    def any_call(node: ast.AST, scope: Any) -> str | None:
        return "call" if isinstance(node, ast.Call) else None

    check_matcher(any_call, exp_outer)
    all_calls = sum(1 for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call))
    assert len(tree.hits(Matcher(any_call, descend=True), within=["pkg.m"])) == all_calls

    # Multi-label matcher counts each returned label independently on the same node.
    def multi(node: ast.AST, scope: Any) -> list[str] | None:
        if scope.is_docstring(node):
            return None
        txt = literal_text(node)
        return ["a", "b"] if txt is not None and "needle" in txt else None

    rep_multi = sites(tree, multi, rule="m", fix="fix", per="module", within=["pkg.m"])
    assert dict(rep_multi.found) == ({"pkg.m[a]": len(exp_lits), "pkg.m[b]": len(exp_lits)} if exp_lits else {})


@FAST
@given(
    parts=st.lists(
        st.one_of(st.text(alphabet="abc123 _-:", min_size=0, max_size=8), st.just(None)),
        min_size=0,
        max_size=6,
    ),
    non_str=st.sampled_from([0, 42, True, False, None, b"bytes"]),
)
def test_literal_text_extracts_static_strings_and_ignores_non_strings(
    parts: list[str | None],
    non_str: Any,
) -> None:
    joined = "".join(p for p in parts if p is not None)
    assert literal_text(ast.Constant(value=joined)) == joined
    values: list[ast.expr] = [
        ast.Constant(value=p) if p is not None else ast.FormattedValue(value=ast.Name(id="x"), conversion=-1)
        for p in parts
    ]
    assert literal_text(ast.JoinedStr(values=values)) == joined
    assert literal_text(ast.Constant(value=non_str)) is None
    assert literal_text(ast.Name(id="x")) is None


# ---------------------------------------------------------------------------
# Property 6: Tree line counting oracle
# ---------------------------------------------------------------------------


@FAST
@given(
    line_kinds=st.lists(
        st.sampled_from(["blank", "comment", "code", "code_comment", "docstring"]),
        min_size=0,
        max_size=20,
    ),
    trailing_nl=st.booleans(),
)
def test_tree_lines_physical_and_code_match_reference_oracle(
    line_kinds: list[str],
    trailing_nl: bool,
) -> None:
    lines: list[str] = []
    expected_code = 0
    for idx, kind in enumerate(line_kinds):
        if kind == "blank":
            lines.append("   " if idx % 2 else "")
        elif kind == "comment":
            lines.append("  # just a comment")
        elif kind == "code":
            lines.append(f"x_{idx} = {idx}")
            expected_code += 1
        elif kind == "code_comment":
            lines.append(f"y_{idx} = {idx}  # trailing")
            expected_code += 1
        else:
            lines.extend(['"""line one', "", 'line three"""'])
            expected_code += 3
    source = "\n".join(lines) + ("\n" if (lines and trailing_nl) else "")
    tree = Tree.from_sources({"m.py": source})
    assert tree._problems == ()
    assert tree.lines(code=False) == {"m.py": len(source.splitlines())}
    assert tree.lines(code=True) == {"m.py": expected_code}
