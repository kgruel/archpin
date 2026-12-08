"""layers(), imports() and sites() selection: review fixes 1, 2, 4 and the imports half of 7."""

import pytest

from ratchets import ALL, RUNTIME, Allow, Exempt, Tree, call_to, imports, layers, sites

SIFTD_LIKE = {
    "app/__init__.py": "from app.api import run\n",
    "app/api/__init__.py": "from app.storage import db\n",
    "app/storage/__init__.py": "",
    "app/storage/db.py": "",
    "app/cli/__init__.py": "from app import api\n",
}
GROUPS = {"api": ["app", "app.api.*"], "storage": ["app.storage.*"], "cli": ["app.cli.*"]}
MAY = {"api": ["storage"], "storage": [], "cli": ["api"]}


def test_layers_clean_tree_passes():
    layers(Tree.from_sources(SIFTD_LIKE), rule="layers", groups=GROUPS, may_import=MAY).check()


# Fix 1: a bare pattern is exact. Under longest-prefix grouping, "app" in groups["api"] silently
# made every new top-level module part of api.
def test_a_new_top_level_module_is_ungrouped_not_absorbed_by_the_root_package():
    tree = Tree.from_sources({**SIFTD_LIKE, "app/rogue.py": "from app.storage import db\n"})
    report = layers(tree, rule="layers", groups=GROUPS, may_import=MAY)
    assert report.keys("UNGROUPED") == {"app.rogue"}
    assert report.keys("NEW") == set()


def test_subtree_patterns_cover_the_package_and_everything_below_and_deeper_wins():
    tree = Tree.from_sources({**SIFTD_LIKE, "app/api/deep/x.py": "from app.cli import y\n", "app/cli/y.py": ""})
    report = layers(
        tree, rule="layers", groups={**GROUPS, "deep": ["app.api.deep.*"]}, may_import={**MAY, "deep": ["cli"]}
    )
    assert report.findings == (), report.render()


def test_layer_violation_names_the_groups_and_is_allowlistable():
    tree = Tree.from_sources({**SIFTD_LIKE, "app/cli/query.py": "def run():\n    from app.storage import db\n"})
    report = layers(tree, rule="layers", groups=GROUPS, may_import=MAY)
    assert report.keys() == {"app.cli.query -> app.storage.db"}
    assert "cli -> storage; cli may import: api" in report.findings[0].detail
    assert report.findings[0].where == "app/cli/query.py:2"
    exempt = Allow(pin=1, entries={"app.cli.query -> app.storage.db": Exempt("migration shim")})
    layers(tree, rule="layers", groups=GROUPS, may_import=MAY, allow=exempt).check()


def test_layer_declarations_are_checked():
    tree = Tree.from_sources(SIFTD_LIKE)
    report = layers(
        tree,
        rule="layers",
        groups={**GROUPS, "ghost": ["app.nowhere.*"], "dup": ["app.cli.*"]},
        may_import={**MAY, "storage": ["cli", "missing"], "cli": ["api", "storage"]},
    )
    assert report.keys("DECLARATION") >= {"app.nowhere.*", "missing", "app.cli"}  # app.cli: tied groups
    assert len(report.keys("CYCLE")) == 1


def test_a_group_listing_itself_is_not_a_cycle():
    report = layers(
        Tree.from_sources(SIFTD_LIKE), rule="layers", groups=GROUPS, may_import={**MAY, "api": ["api", "storage"]}
    )
    assert report.findings == (), report.render()


def test_a_cycle_is_reported_the_same_whatever_the_declaration_order():
    tree = Tree.from_sources({f"{m}.py": "" for m in "abcd"})
    groups = {m: [m] for m in "abcd"}
    may = {"a": ["b"], "b": ["a"], "c": ["d"], "d": ["c"]}
    renders = {
        layers(tree, rule="l", groups=dict(reversed(groups.items())), may_import=dict(order)).render()
        for order in (may.items(), reversed(may.items()))
    }
    assert len(renders) == 1, renders


def test_an_import_of_an_ungrouped_module_under_the_tree_root_fails():
    tree = Tree.from_sources({**SIFTD_LIKE, "app/cli/x.py": "import app.vanished.thing\n"})
    report = layers(tree, rule="layers", groups=GROUPS, may_import=MAY)
    assert report.keys("UNGROUPED") == {"app.cli.x -> app.vanished.thing"}


def test_ungrouped_import_findings_are_one_per_edge_and_never_for_a_tied_module():
    twice = "import app.vanished.thing\ndef f():\n    import app.vanished.thing\n"
    tree = Tree.from_sources({**SIFTD_LIKE, "app/cli/x.py": twice, "app/cli/y.py": "import app.storage.db\n"})
    report = layers(
        tree, rule="layers", groups={**GROUPS, "dup": ["app.storage.db"], "db": ["app.storage.db"]}, may_import=MAY
    )
    assert [f.key for f in report.findings if f.kind == "UNGROUPED"] == ["app.cli.x -> app.vanished.thing"]
    assert "app.storage.db" in report.keys("DECLARATION")


def test_layers_require_every_computed_import_to_be_declared():
    tree = Tree.from_sources(
        {**SIFTD_LIKE, "app/api/lazy.py": "import importlib\ndef get(n):\n    return importlib.import_module(n)\n"}
    )
    report = layers(tree, rule="layers", groups=GROUPS, may_import=MAY)
    assert report.keys("NEW") == {"app.api.lazy::get[import_module]"}
    declared = Allow(pin=1, entries={"app.api.lazy::get[import_module]": Exempt("names come from a literal table")})
    layers(tree, rule="layers", groups=GROUPS, may_import=MAY, unresolved=declared).check()


def test_report_found_includes_the_computed_imports_a_rule_audits():
    tree = Tree.from_sources(
        {**SIFTD_LIKE, "app/api/lazy.py": "import importlib\ndef get(n):\n    return importlib.import_module(n)\n"}
    )
    key = "app.api.lazy::get[import_module]"
    assert key in layers(tree, rule="layers", groups=GROUPS, may_import=MAY).found
    assert key in imports(tree, rule="pure", within=["app.api.*"], only=["app"], fix="").found


# Fix 2: stream-archiver's resolution table (hackernews/tests/architecture/test_imports.py:168-186),
# run through imports(only=...). The root-only reading resolved both `from urllib import parse` and
# `from urllib import request` to `urllib`, failing rows 7 and 13.
PURE = ["__future__", "re", "datetime", "urllib.parse", "bs4", "hackernews_sdk.errors", "hackernews_sdk.models"]
TABLE = [
    ("from hackernews_sdk.http import Transport", {"hackernews_sdk.http"}),
    ("from . import http", {"hackernews_sdk.http"}),
    ("from hackernews_sdk import web", {"hackernews_sdk.web"}),
    ("from .web import WebClient", {"hackernews_sdk.web"}),
    ("import hackernews_sdk", {"hackernews_sdk"}),
    ("import urllib.request", {"urllib.request"}),
    ("from urllib import request", {"urllib.request"}),
    ("import socket", {"socket"}),
    ("from httpx import Client", {"httpx"}),
    ("from hackernews_sdk.models import Page", set()),
    ("from .errors import ParseError", set()),
    ("from . import errors", set()),
    ("from urllib import parse", set()),
    ("from urllib.parse import urljoin", set()),
    ("from datetime import UTC", set()),
]


@pytest.mark.parametrize(("line", "expected"), TABLE, ids=[row[0] for row in TABLE])
def test_allow_only_checks_full_module_names(line, expected):
    tree = Tree.from_sources(
        {
            "hackernews_sdk/__init__.py": "",
            "hackernews_sdk/parse.py": line + "\n",
            **{f"hackernews_sdk/{m}.py": "" for m in ("http", "web", "errors", "models")},
        }
    )
    report = imports(tree, rule="pure", within=["hackernews_sdk.parse"], only=PURE, stdlib=False, kinds=ALL, fix="")
    assert {key.split(" -> ")[1] for key in report.keys("NEW")} == expected


def test_forbid_resolves_from_imports_of_a_strict_parent():
    tree = Tree.from_sources({"m.py": "from urllib import request, parse\nfrom os import path\n"})
    report = imports(tree, rule="r", within=["m"], forbid=["urllib.request"], fix="")
    assert report.keys() == {"m -> urllib.request"}


# Fix 4: exclude= keeps "the whole package except X" honest as the package grows.
def test_exclude_subtracts_from_the_selection_and_new_modules_stay_in_scope():
    files = {
        "app/__init__.py": "",
        "app/storage/__init__.py": "import sqlite3\nsqlite3.connect('x')\n",
        "app/storage/db.py": "import sqlite3\nsqlite3.connect('y')\n",
        "app/brand_new.py": "import sqlite3\nsqlite3.connect('z')\n",
    }
    tree = Tree.from_sources(files)
    connect = call_to("connect")
    assert sites(tree, connect, rule="r", fix="", exclude=["app.storage.*"]).keys() == {
        "app.brand_new::<module>[connect]"
    }
    assert imports(tree, rule="r", within=["app.*"], exclude=["app.storage.*"], forbid=["sqlite3"], fix="").keys() == {
        "app.brand_new -> sqlite3"
    }
    assert sites(tree, connect, rule="r", fix="", within=["app.*"], exclude=["app.storage"]).keys() == {
        "app.brand_new::<module>[connect]",
        "app.storage.db::<module>[connect]",
    }


def test_a_selection_that_exclude_empties_is_a_declaration_finding():
    """Both patterns match modules, but nothing is left to check."""
    tree = Tree.from_sources({"p/__init__.py": "import os\n", "p/m.py": "os.go()\n"})
    for report in (
        sites(tree, call_to("go"), rule="r", fix="", within=["p.*"], exclude=["p.*"]),
        imports(tree, rule="r", within=["p.*"], exclude=["p.*"], forbid=["os"], fix=""),
        sites(tree, call_to("go"), rule="r", fix="", exclude=["p.*"]),
    ):
        assert report.examined == 0 and report.keys() == {"selection"}, report.render()


def test_a_star_import_from_a_parent_of_a_forbidden_module_is_forbidden():
    """`from urllib import *` can bind urllib.request; ratchets does not read `__all__`, so it says so."""
    tree = Tree.from_sources({"m.py": "from urllib import *\nfrom os import *\n"})
    assert imports(tree, rule="r", within=["m"], forbid=["urllib.request"], fix="").keys() == {"m -> urllib.*"}


def test_a_pattern_that_selects_nothing_is_a_declaration_finding():
    tree = Tree.from_sources({"app/__init__.py": ""})
    report = sites(tree, call_to("x"), rule="r", fix="", within=["app.typo.*"], exclude=["gone"])
    assert report.keys("DECLARATION") == {"app.typo.*", "gone"}


# Fix 7, the imports() half: a computed import cannot slip past an allow-only claim.
def test_allow_only_imports_require_computed_imports_to_be_declared():
    tree = Tree.from_sources({"pkg/__init__.py": "", "pkg/parse.py": "def load(p):\n    __import__(p)\n"})

    def pure(unresolved=None):
        return imports(tree, rule="pure", within=["pkg.parse"], only=["pkg"], fix="", unresolved=unresolved)

    assert pure().keys() == {"pkg.parse::load[__import__]"}
    pure(Allow(pin=1, entries={"pkg.parse::load[__import__]": Exempt("plugin hook")})).check()


def test_dunder_import_with_a_fromlist_cannot_slip_past_layers_or_forbid():
    cli = "def f(kw):\n    __import__('pkg', None, None, ['storage'])\n    __import__('pkg', fromlist=['storage'])\n"
    tree = Tree.from_sources({"pkg/__init__.py": "", "pkg/storage.py": "", "pkg/cli.py": cli})
    assert imports(tree, rule="r", within=["pkg.cli"], forbid=["pkg.storage"], fix="").keys() == {
        "pkg.cli -> pkg.storage"
    }
    groups = {"cli": ["pkg.cli"], "root": ["pkg"], "storage": ["pkg.storage"]}
    report = layers(tree, rule="l", groups=groups, may_import={"cli": ["root"]})
    assert report.keys() == {"pkg.cli -> pkg.storage"}
    # Unpacked arguments may carry a fromlist or a level: computed, so layers() wants it declared.
    tree = Tree.from_sources(
        {"pkg/__init__.py": "", "pkg/storage.py": "", "pkg/cli.py": cli + "    __import__('pkg', **kw)\n"}
    )
    assert layers(tree, rule="l", groups=groups, may_import={"cli": ["root"]}).keys("NEW") == {
        "pkg.cli -> pkg.storage",
        "pkg.cli::f[__import__]",
    }


def test_forbid_only_imports_check_computed_imports_only_when_asked():
    tree = Tree.from_sources({"m.py": "def load(p):\n    __import__(p)\n"})

    def forbid(unresolved=None):
        return imports(tree, rule="r", within=["m"], forbid=["httpx"], fix="", unresolved=unresolved)

    forbid().check()
    assert forbid(Allow()).keys() == {"m::load[__import__]"}


def test_imports_without_forbid_or_only_is_a_declaration_finding():
    report = imports(Tree.from_sources({"m.py": ""}), rule="r", within=["m"], fix="")
    assert report.keys("DECLARATION") == {"imports()"}


def test_stdlib_is_admitted_under_only_unless_turned_off():
    tree = Tree.from_sources({"m.py": "import json\nimport wcwidth\nimport requests\n"})
    assert imports(tree, rule="r", within=["m"], only=["wcwidth"], fix="").keys() == {"m -> requests"}
    assert imports(tree, rule="r", within=["m"], only=["wcwidth"], stdlib=False, fix="").keys() == {
        "m -> json",
        "m -> requests",
    }


def test_kinds_select_which_edges_a_rule_sees():
    tree = Tree.from_sources({"m.py": "if TYPE_CHECKING:\n    import bad\n"})
    imports(tree, rule="r", within=["m"], forbid=["bad"], fix="").check()
    assert imports(tree, rule="r", within=["m"], forbid=["bad"], kinds=ALL, fix="").keys() == {"m -> bad"}


def test_dynamic_and_computed_imports_under_type_checking_never_run():
    source = (
        "import importlib\nif TYPE_CHECKING:\n    importlib.import_module('bad')\n    importlib.import_module(name)\n"
    )
    tree = Tree.from_sources({"m.py": source})
    assert [(e.target, e.kind) for e in tree.edges(ALL) if e.target == "bad"] == [("bad", "typing")]

    def pure(kinds):
        return imports(tree, rule="r", within=["m"], only=["m"], kinds=kinds, fix="")

    def layered(kinds):
        return layers(tree, rule="l", groups={"m": ["m"]}, may_import={}, kinds=kinds)

    pure(RUNTIME).check()
    layered(RUNTIME).check()
    assert pure(ALL).keys() == {"m -> bad", "m::<module>[import_module]"}
    assert layered(ALL).keys() == {"m::<module>[import_module]"}
