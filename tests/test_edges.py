from __future__ import annotations

import ast
import inspect
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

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
    for root in ("a", "b"):
        (tmp_path / root / "tests").mkdir(parents=True)
        (tmp_path / root / "tests" / "conftest.py").write_text("")
    with pytest.raises(ValueError) as info:
        Tree.load(tmp_path / "a" / "tests", tmp_path / "b" / "tests", repo=tmp_path)
    assert str(info.value) == (
        "module 'tests.conftest' comes from both a/tests/conftest.py and b/tests/conftest.py: "
        "load them as separate trees, or name the modules with Tree(files)"
    )


def test_load_handles_encoding_bom_line_endings_pycache_directories_and_corrupt_bytes(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    (pkg / "folder.py").mkdir(parents=True)
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "stale.py").write_text("import stale\n")
    (pkg / "__init__.py").write_bytes(b"\xef\xbb\xbfx = 1\r\ny = 2\r\n")
    (pkg / "latin.py").write_bytes("# -*- coding: latin-1 -*-\nname = 'café'\n".encode("latin-1"))
    (pkg / "classic_mac.py").write_bytes(b"x = 1\ry = 2\r")
    (pkg / "corrupt.py").write_bytes(b"x = '\xff'\n")

    tree = Tree.load(pkg, repo=tmp_path)
    assert tree.modules == {"pkg", "pkg.latin", "pkg.classic_mac", "pkg.corrupt"}
    assert tree.lines() == {"pkg/__init__.py": 2, "pkg/latin.py": 2, "pkg/classic_mac.py": 2, "pkg/corrupt.py": 1}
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
    assert Tree.from_sources({"bad.py": 'x = """open\n\n'}).lines(code=True) == {"bad.py": 2}


def _too_deep_for_ast() -> str:
    n = 20_000
    while n <= 2_000_000:
        src = "x = " + " + ".join(["a"] * n) + "\n"
        try:
            ast.parse(src)
        except RecursionError:
            return src
        n *= 2
    pytest.fail("ast.parse did not hit RecursionError up to 2_000_000 chained additions")


def test_deep_valid_source_is_walked_and_recursion_limit_source_is_unparsable() -> None:
    chain = "x = " + " + ".join(["go()"] * 2000) + "\n"
    elifs = (
        "if a:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(500)) + "else:\n    import deep\n"
    )
    too_deep = _too_deep_for_ast()
    tree = Tree.from_sources({"chain.py": chain, "elifs.py": elifs, "too_deep.py": too_deep})
    assert [e.target for e in tree.edges()] == ["deep"]
    report = sites(tree, call_to("go"), rule="r", fix="")
    assert report.found == {"chain::<module>[go]": 2000}
    assert report.keys("UNPARSABLE") == {"too_deep.py"}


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
    tree = Tree.from_sources({"a.py": COMPUTED})
    report = layers(tree, rule="r", groups={"a": ["a"]}, may_import={}, kinds=kinds)
    assert report.keys("NEW") == {"a::<module>[import_module]", "a::f[import_module]"}
    assert report.found["a::<module>[import_module]"] == (2 if "typing" in kinds else 1)
    assert imports(tree, rule="r", within=["a"], only=[], fix="", kinds=kinds).found == report.found


def test_dogfood_no_message_uses_the_pre_rename_name() -> None:
    tree = Tree.load(REPO / "src" / "archpin", repo=REPO)
    sites(
        tree,
        literal(r"(?i)\bratchet\b", label="pre-rename name"),
        rule="no pre-rename name",
        fix="say archpin, or name the rule",
    ).check()


def test_report_check_raises_its_rendering() -> None:
    rep = Allow().check({"k": 1}, rule="r", fix="do the thing")
    with pytest.raises(AssertionError) as info:
        rep.check()
    assert str(info.value) == rep.render()
    assert rep.render().splitlines()[:2] == ["archpin 'r': 1 finding (examined 1)", "  NEW  k"]


def test_a_layers_finding_names_both_layers_and_each_pin_location() -> None:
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
        allow_computed=Allow(pin=1),
    )
    edge_finding = next(f for f in layer_rep.findings if f.key == "app.cli -> app.db")
    assert "cli -> storage; cli may import: api" in edge_finding.detail
    assert edge_finding.where == "app/cli.py:3"
    assert sorted((f.kind, f.where) for f in layer_rep.findings if f.kind == "PIN") == [
        ("PIN", "allowlist"),
        ("PIN", "computed-import allowlist"),
    ]


def test_allow_computed_holds_computed_imports_and_unresolved_is_gone() -> None:
    tree = Tree.from_sources(
        {"app/__init__.py": "", "app/cli.py": "import importlib\ndef run(n):\n    importlib.import_module(n)\n"}
    )
    held = Allow(pin=1, entries={"app.cli::run[import_module]": Exempt("names come from the plugins table")})
    imports(tree, rule="r", within=["app.*"], only=["app"], fix="fix", allow_computed=held).check()
    layers(tree, rule="r", groups={"app": ["app.*"]}, may_import={}, allow_computed=held).check()
    stale = imports(tree, rule="r", within=["app.*"], only=["app"], fix="fix", allow_computed=Allow(pin=1))
    assert {(f.kind, f.where) for f in stale.findings} == {
        ("PIN", "computed-import allowlist"),
        ("NEW", "app/cli.py:3"),
    }
    assert "unresolved" not in inspect.signature(imports).parameters
    assert "unresolved" not in inspect.signature(layers).parameters


def test_each_keyword_a_finding_names_is_a_parameter_of_its_rule() -> None:
    """A finding's fix tells the caller which argument to change. A keyword the rule does not take
    sends them to a TypeError."""
    tree = Tree.from_sources(
        {"app/__init__.py": "", "app/cli.py": "import importlib\ndef run(n):\n    importlib.import_module(n)\n"}
    )
    reports = [
        (imports, imports(tree, rule="r", within=["app.*"], only=["app"], fix="f")),
        (imports, imports(tree, rule="r", within=["app.*"], fix="f")),
        (imports, imports(tree, rule="r", within=["app.*"], exclude=["app.*"], forbid=["x"], fix="f")),
        (layers, layers(tree, rule="r", groups={"app": ["app.*"]}, may_import={"app": ["ghost"]})),
    ]
    for rule, report in reports:
        named: list[tuple[str, str]] = []
        for finding in report.findings:
            text = f"{finding.detail} {finding.fix}"
            for call, args in re.findall(r"\b(\w+)\(([^)]*)\)", text):  # Exempt(why=...) names Exempt's keyword
                named += [(call, keyword) for keyword in re.findall(r"\b(\w+)=", args)]
            outside = re.sub(r"\b\w+\([^)]*\)", "", text)
            named += [(rule.__name__, keyword) for keyword in re.findall(r"\b(\w+)=", outside)]
        assert any(owner == rule.__name__ for owner, _ in named), f"no keyword of {rule.__name__}() is named"
        unknown = [(o, k) for o, k in named if k not in inspect.signature(getattr(archpin, o)).parameters]
        assert unknown == [], f"keywords their callable does not take, from {rule.__name__}()"


def test_a_door_says_why_it_is_the_owner_as_an_exempt_says_why_it_is_debt() -> None:
    untyped_door = cast(Any, archpin.Door)
    why = "the adapter SDK opens other tools' databases and never reaches into storage"
    doors = {
        "owner": archpin.Door(why, ref="adapters/README.md"),
        "blank": archpin.Door("  "),
        "moved": archpin.Door(why, count=2),
        "typo": untyped_door(3),
    }
    report = Allow().check({"owner": 1, "blank": 1, "typo": 1}, rule="r", fix="fix", doors=doors)
    assert {(f.kind, f.key, f.where) for f in report.findings} == {
        ("BLANK_WHY", "blank", "doors"),
        ("MISSING_DOOR", "moved", "doors"),
        ("DECLARATION", "typo", "doors"),
    }
    by_key = {f.key: f for f in report.findings}
    assert by_key["moved"].detail == f"the door is declared 2 ({why}), found 0"
    assert by_key["typo"].detail == "Door.why is int, not str"
    with pytest.raises(TypeError, match="why"):
        untyped_door()
    (grown,) = Allow().check({"k": 3}, rule="r", fix="fix", doors={"k": archpin.Door(why)}).findings
    assert grown.fix == "fix; if the owner itself changed, set count 1 -> 3"


def test_scope_gives_a_matcher_module_path_qualname_and_source() -> None:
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


@pytest.mark.parametrize("pin", ["3", 3.0, None, True])
def test_an_ill_typed_pin_has_each_fix_edit_the_sum_of_the_counts(pin: Any) -> None:
    report = Allow(pin=pin, entries={"a": Exempt("debt", count=2), "c": Exempt("debt")}).check(
        {"a": 3, "b": 1}, rule="r", fix="fix"
    )
    assert {f.kind: f.fix.rpartition("pin ")[2] for f in report.findings} == {
        "DECLARATION": "set pin=3: the sum of every count",
        "NEW": "3 -> 4",
        "COUNT_UP": "3 -> 4",
        "VANISHED": "3 -> 2",
    }


@pytest.mark.parametrize("entries", [[], ("k",)])
def test_an_allowlist_that_is_not_a_mapping_is_named_in_the_type_error(entries: Any) -> None:
    tree = Tree.from_sources({"app/a.py": "import app.b\n", "app/b.py": ""})
    bad, kind = Allow(entries=entries), type(entries).__name__
    groups, may_import = {"app": ["app.*"]}, {"app": []}
    with pytest.raises(TypeError, match=f"^allowlist entries is {kind},"):
        imports(tree, rule="r", within=["app.*"], forbid=["app.b"], fix="fix", allow=bad)
    with pytest.raises(TypeError, match=f"^computed-import allowlist entries is {kind},"):
        imports(tree, rule="r", within=["app.*"], forbid=["app.b"], fix="fix", allow_computed=bad)
    with pytest.raises(TypeError, match=f"^allowlist entries is {kind},"):
        layers(tree, rule="r", groups=groups, may_import=may_import, allow=bad)
    with pytest.raises(TypeError, match=f"^computed-import allowlist entries is {kind},"):
        layers(tree, rule="r", groups=groups, may_import=may_import, allow_computed=bad)


CYCLE_REPORT = """
from archpin import Tree, layers
groups = {g: [f"app.{g}"] for g in ("a", "y", "y2", "z", "z2")}
tree = Tree.from_sources({f"app/{g}.py": "" for g in groups})
may_import = {"a": ["z", "y"], "y": ["y2"], "y2": ["y"], "z": ["z2"], "z2": ["z"]}
print(sorted(layers(tree, rule="r", groups=groups, may_import=may_import).keys("CYCLE")))
"""


def test_a_layers_cycle_report_is_the_same_under_every_hash_seed() -> None:
    reports = {
        subprocess.run(
            [sys.executable, "-c", CYCLE_REPORT],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in range(8)
    }
    assert len(reports) == 1, reports
