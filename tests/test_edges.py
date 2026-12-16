"""Non-property edge tests: grammar coverage, malformed input, API surface, and formatting pins."""

from __future__ import annotations

import ast
import inspect
import re
import tomllib
from pathlib import Path

import pytest

import archpin
from archpin import (
    ALL,
    COMPUTED_IMPORT,
    Allow,
    Exempt,
    Kind,
    Tree,
    call_to,
    imports,
    layers,
    literal,
    ref_to,
    sites,
)

REPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Purity, zero-dependency, and public API surface pins
# ---------------------------------------------------------------------------


def test_dogfood_the_kit_imports_only_the_standard_library() -> None:
    tree = Tree.load(REPO / "src" / "archpin", repo=REPO)
    imports(
        tree,
        rule="stdlib only",
        within=["archpin.*"],
        only=["archpin"],
        kinds=ALL,
        fix="archpin is stdlib-only: it must never import pytest or the code it reads",
    ).check()


def test_public_api_surface_and_python_floor() -> None:
    assert sorted(archpin.__all__) == sorted(
        [
            "ALL",
            "COMPUTED_IMPORT",
            "RUNTIME",
            "Allow",
            "Door",
            "Edge",
            "Exempt",
            "Finding",
            "Hit",
            "Kind",
            "Matcher",
            "Report",
            "Scope",
            "Tree",
            "call_to",
            "imports",
            "layers",
            "literal",
            "literal_text",
            "ref_to",
            "sites",
        ]
    )
    for cut in ("surface", "Cap", "file_lines"):
        assert not hasattr(archpin, cut)
    project = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
    assert project["requires-python"] == ">=3.12"
    assert call_to("f").descend is True
    assert ref_to("x").descend is True
    assert COMPUTED_IMPORT.descend is True
    assert literal("x", label="x").descend is False


# ---------------------------------------------------------------------------
# Grammar exhaustiveness ratchet (every ast statement-list field is walked)
# ---------------------------------------------------------------------------


def _statement_list_fields() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for name, cls in vars(ast).items():
        if not (inspect.isclass(cls) and issubclass(cls, ast.AST)) or not cls.__doc__:
            continue
        signature = cls.__doc__.splitlines()[0]
        if not signature.startswith(f"{name}("):
            continue
        found.update((name, field) for field in re.findall(r"\bstmt\* (\w+)", signature))
    return found


NOT_IN_A_SOURCE_FILE = {("Interactive", "body")}

TEMPLATES: dict[tuple[str, str], tuple[str, str, str]] = {
    ("Module", "body"): ("BODY", "eager", "<module>"),
    ("FunctionDef", "body"): ("def g():\n    BODY", "lazy", "g"),
    ("AsyncFunctionDef", "body"): ("async def g():\n    BODY", "lazy", "g"),
    ("ClassDef", "body"): ("class C:\n    BODY", "eager", "C"),
    ("For", "body"): ("for i in y:\n    BODY", "eager", "<module>"),
    ("For", "orelse"): ("for i in y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("AsyncFor", "body"): ("async def g():\n    async for i in y:\n        BODY", "lazy", "g"),
    ("AsyncFor", "orelse"): (
        "async def g():\n    async for i in y:\n        pass\n    else:\n        BODY",
        "lazy",
        "g",
    ),
    ("While", "body"): ("while y:\n    BODY", "eager", "<module>"),
    ("While", "orelse"): ("while y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("If", "body"): ("if y:\n    BODY", "eager", "<module>"),
    ("If", "orelse"): ("if y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("With", "body"): ("with y:\n    BODY", "eager", "<module>"),
    ("AsyncWith", "body"): ("async def g():\n    async with y:\n        BODY", "lazy", "g"),
    ("Try", "body"): ("try:\n    BODY\nexcept E:\n    pass", "eager", "<module>"),
    ("Try", "orelse"): ("try:\n    pass\nexcept E:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("Try", "finalbody"): ("try:\n    pass\nfinally:\n    BODY", "eager", "<module>"),
    ("TryStar", "body"): ("try:\n    BODY\nexcept* E:\n    pass", "eager", "<module>"),
    ("TryStar", "orelse"): ("try:\n    pass\nexcept* E:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("TryStar", "finalbody"): ("try:\n    pass\nexcept* E:\n    pass\nfinally:\n    BODY", "eager", "<module>"),
    ("ExceptHandler", "body"): ("try:\n    pass\nexcept E:\n    BODY", "eager", "<module>"),
    ("match_case", "body"): ("match y:\n    case 1:\n        BODY", "eager", "<module>"),
}


def test_every_statement_list_in_the_grammar_has_a_template() -> None:
    derived = _statement_list_fields() - NOT_IN_A_SOURCE_FILE
    assert derived == set(TEMPLATES), (
        f"unhandled grammar: {sorted(derived - set(TEMPLATES))}; stale templates: {sorted(set(TEMPLATES) - derived)}"
    )


@pytest.mark.parametrize("where", sorted(TEMPLATES), ids=lambda w: ".".join(w))
def test_an_import_and_a_call_planted_in_each_statement_list_are_found(where: tuple[str, str]) -> None:
    template, kind, scope = TEMPLATES[where]
    marker = re.search(r"^( *)BODY", template, re.M)
    assert marker is not None
    indent = marker.group(1)
    source = template.replace("BODY", f"import planted_mod\n{indent}planted_call()")
    planted_in = next(node for node in ast.walk(ast.parse(source)) if type(node).__name__ == where[0])
    assert any(isinstance(s, ast.Import) for s in getattr(planted_in, where[1])), "template plants the wrong field"

    tree = Tree.from_sources({"m.py": source})
    assert [(e.target, e.kind, e.scope) for e in tree.edges(ALL)] == [("planted_mod", kind, scope)]
    assert sites(tree, call_to("planted_call"), rule="g", fix="").found == {f"m::{scope}[planted_call]": 1}


# ---------------------------------------------------------------------------
# Malformed input, syntax/encoding/recursion errors, and unresolvable imports
# ---------------------------------------------------------------------------

BAD_KEYS = [
    "/abs/mod.py",
    "pkg\\mod.py",
    "pkg/mod.txt",
    "../mod.py",
    "__init__.py",
    ".py",
    "./mod.py",
    "pkg//mod.py",
    "pkg/./mod.py",
    "pkg/.py",
    "pkg/a.b.py",
]


@pytest.mark.parametrize("bad", BAD_KEYS)
def test_from_sources_rejects_invalid_module_paths(bad: str) -> None:
    with pytest.raises(ValueError):
        Tree.from_sources({bad: ""})


def test_duplicate_module_names_and_non_directory_load_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="module 'p.m'"):
        Tree.from_sources({"p/m.py": "", "p/m/__init__.py": ""})
    not_a_dir = tmp_path / "file.py"
    not_a_dir.write_text("")
    with pytest.raises(ValueError, match="not a package directory"):
        Tree.load(not_a_dir, repo=tmp_path)


def test_a_duplicate_module_name_names_the_remedy(tmp_path: Path) -> None:
    """Several `tests/` packages collide in `Tree.load`; the error says what to do instead."""
    for root in ("a", "b"):
        (tmp_path / root / "tests").mkdir(parents=True)
        (tmp_path / root / "tests" / "conftest.py").write_text("")
    with pytest.raises(ValueError) as info:
        Tree.load(tmp_path / "a" / "tests", tmp_path / "b" / "tests", repo=tmp_path)
    assert str(info.value) == (
        "module 'tests.conftest' comes from both a/tests/conftest.py and b/tests/conftest.py: "
        "load them as separate trees, or name the modules with Tree(files)"
    )


def test_load_handles_encoding_bom_pycache_directories_and_corrupt_bytes(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    (pkg / "folder.py").mkdir(parents=True)
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "stale.py").write_text("import stale\n")
    (pkg / "__init__.py").write_bytes(b"\xef\xbb\xbfx = 1\r\ny = 2\r\n")
    (pkg / "latin.py").write_bytes("# -*- coding: latin-1 -*-\nname = 'café'\n".encode("latin-1"))
    (pkg / "corrupt.py").write_bytes(b"x = '\xff'\n")

    tree = Tree.load(pkg, repo=tmp_path)
    assert tree.modules == {"pkg", "pkg.latin", "pkg.corrupt"}
    assert tree.lines() == {"pkg/__init__.py": 2, "pkg/latin.py": 2, "pkg/corrupt.py": 1}
    report = sites(tree, literal("café", label="cafe"), rule="r", fix="")
    assert report.found == {"pkg.latin::<module>[cafe]": 1}
    assert report.keys("UNPARSABLE") == {"pkg/corrupt.py"}, report.render()


def test_unparsable_and_unresolvable_inputs_fail_every_rule_and_cannot_be_allowlisted() -> None:
    tree = Tree.from_sources(
        {
            "p/__init__.py": "",
            "p/ok.py": "x = 1\n",
            "p/bad.py": "def broken(:\n",
            "p/up.py": "from ... import x\n",
            "top.py": "from . import y\n",
        }
    )
    reports = [
        sites(tree, call_to("x"), rule="s", fix="", allow=Allow(pin=1, entries={"p/bad.py": Exempt("try")})),
        imports(tree, rule="i", within=["p.ok"], forbid=["os"], fix=""),
        layers(tree, rule="l", groups={"all": ["p.*", "top"]}, may_import={}),
    ]
    for report in reports:
        assert report.keys("UNPARSABLE") == {"p/bad.py"}, report.render()
        assert report.keys("UNRESOLVABLE") == {"p.up -> ...", "top -> ."}, report.render()
        assert any(f.where == "p/bad.py:1" for f in report.findings)
    assert "p.bad" in tree.modules
    # Untokenizable source falls back to physical line count under lines(code=True).
    assert Tree.from_sources({"bad.py": 'x = """open\n\n'}).lines(code=True) == {"bad.py": 2}


def test_deep_valid_source_is_walked_and_recursion_limit_source_is_unparsable() -> None:
    chain = "x = " + " + ".join(["go()"] * 2000) + "\n"
    elifs = (
        "if a:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(500)) + "else:\n    import deep\n"
    )
    too_deep = "x = " + " + ".join(["a"] * 100_000) + "\n"  # exceeds ast.parse recursion/C-stack limit on 3.12-3.14
    tree = Tree.from_sources({"chain.py": chain, "elifs.py": elifs, "too_deep.py": too_deep})
    assert [e.target for e in tree.edges()] == ["deep"]
    report = sites(tree, call_to("go"), rule="r", fix="")
    assert report.found == {"chain::<module>[go]": 2000}
    assert report.keys("UNPARSABLE") == {"too_deep.py"}


# ---------------------------------------------------------------------------
# Declaration edges, Scope contract, and human-readable formatting pins
# ---------------------------------------------------------------------------


def test_selection_and_imports_declaration_edges() -> None:
    tree = Tree.from_sources({"p/__init__.py": "import os\n", "p/m.py": "os.go()\n"})
    for report in (
        sites(tree, call_to("go"), rule="r", fix="", within=["p.*"], exclude=["p.*"]),
        imports(tree, rule="r", within=["p.*"], exclude=["p.*"], forbid=["os"], fix=""),
        sites(tree, call_to("go"), rule="r", fix="", exclude=["p.*"]),
    ):
        assert report.examined == 0 and report.keys("DECLARATION") == {"selection"}, report.render()

    assert sites(tree, call_to("x"), rule="r", fix="", within=["p.typo.*"], exclude=["gone"]).keys("DECLARATION") == {
        "p.typo.*",
        "gone",
    }
    assert imports(tree, rule="r", within=["p.m"], fix="").keys("DECLARATION") == {"imports()"}


COMPUTED = (
    "import importlib\nfrom typing import TYPE_CHECKING\n"
    "importlib.import_module(top)\n"
    "def f(x):\n    return importlib.import_module(x)\n"
    "if TYPE_CHECKING:\n    importlib.import_module(t)\n"
)


@pytest.mark.parametrize("kinds", [frozenset(), frozenset({"eager"}), frozenset({"lazy"}), ALL])
def test_kinds_admits_typing_computed_imports_and_filters_no_other(kinds: frozenset[Kind]) -> None:
    """`kinds` filters edges, not computed imports: one at module level or in a function is held against `unresolved`
    whatever `kinds` is; one under `if TYPE_CHECKING:` only when `kinds` has typing (DESIGN.md, computed imports)."""
    tree = Tree.from_sources({"a.py": COMPUTED})
    report = layers(tree, rule="r", groups={"a": ["a"]}, may_import={}, kinds=kinds)
    assert report.keys("NEW") == {"a::<module>[import_module]", "a::f[import_module]"}
    assert report.found["a::<module>[import_module]"] == (2 if "typing" in kinds else 1)  # the typing site's scope
    assert imports(tree, rule="r", within=["a"], only=[], fix="", kinds=kinds).found == report.found


def test_dogfood_no_message_uses_the_pre_rename_name() -> None:
    """The package was renamed from `ratchet` (3f846dc); no string it prints may still say so."""
    tree = Tree.load(REPO / "src" / "archpin", repo=REPO)
    sites(
        tree,
        literal(r"(?i)\bratchet\b", label="pre-rename name"),
        rule="no pre-rename name",
        fix="say archpin, or name the rule",
    ).check()


def test_human_readable_formatting_and_scope_source_contract() -> None:
    # Report.render() header/indent pin and Report.check() raising exact render().
    rep = Allow().check({"k": 1}, rule="r", fix="do the thing")
    with pytest.raises(AssertionError) as info:
        rep.check()
    assert str(info.value) == rep.render()
    assert rep.render().splitlines()[:2] == ["archpin 'r': 1 finding (examined 1)", "  NEW  k"]

    # layers() violation detail names the source/target groups and allowed list; allow= vs unresolved= PIN locations.
    tree = Tree.from_sources(
        {
            "app/cli.py": "import importlib\ndef run(n):\n    from app import db\n    importlib.import_module(n)\n",
            "app/api.py": "",
            "app/db.py": "",
        }
    )
    layer_rep = layers(
        tree,
        rule="layers",
        groups={"cli": ["app.cli"], "api": ["app.api"], "storage": ["app.db"]},
        may_import={"cli": ["api"], "api": ["storage"]},
        allow=Allow(pin=1),
        unresolved=Allow(pin=1),
    )
    edge_finding = next(f for f in layer_rep.findings if f.key == "app.cli -> app.db")
    assert "cli -> storage; cli may import: api" in edge_finding.detail
    assert edge_finding.where == "app/cli.py:3"
    assert sorted((f.kind, f.where) for f in layer_rep.findings if f.kind == "PIN") == [
        ("PIN", "allowlist"),
        ("PIN", "unresolved allowlist"),
    ]

    # Scope exposes module, path, qualname, source (for get_source_segment), and is_docstring.
    source = '"""doc"""\nclass K:\n    def f(self):\n        "fdoc"\n        return "text"\n'
    seen: list[tuple[str, str, str, bool, str | None]] = []

    def spy(node: ast.AST, scope: archpin.Scope) -> None:
        if isinstance(node, ast.Constant):
            seen.append(
                (
                    scope.module,
                    scope.path,
                    scope.qualname,
                    scope.is_docstring(node),
                    ast.get_source_segment(scope.source, node),
                )
            )

    Tree.from_sources({"pkg/k.py": source}).hits(spy)
    assert seen == [
        ("pkg.k", "pkg/k.py", "<module>", True, '"""doc"""'),
        ("pkg.k", "pkg/k.py", "K.f", True, '"fdoc"'),
        ("pkg.k", "pkg/k.py", "K.f", False, '"text"'),
    ]
