"""Invariants 3-6 over a corpus of trees: actionable, order independent, loud, and dogfooded."""

import random
import tomllib
from pathlib import Path

import pytest

import ratchets
from ratchets import (
    COMPUTED_IMPORT,
    Allow,
    Door,
    Exempt,
    Tree,
    call_to,
    imports,
    layers,
    literal,
    ref_to,
    sites,
)
from ratchets._ledger import KINDS

REPO = Path(__file__).resolve().parents[1]

CORPUS = {
    "app/__init__.py": "from app.api import run\n",
    "app/api/__init__.py": "from ..storage import db\nimport importlib\ndef run(n):\n    return importlib.import_module(n)\n",
    "app/storage/__init__.py": '"""INSERT INTO events is quoted here, not run."""\n',
    "app/storage/db.py": "def write(c):\n    c.execute(f'INSERT INTO events {1}')\n    c.rollback()\n",
    "app/cli/__init__.py": "from app.storage import db\nimport httpx\n",
    "app/cli/broken.py": "def oops(:\n",
    "app/cli/up.py": "from .... import nowhere\n",
    "app/rogue.py": "from importlib import import_module as _im\n",
}


def corpus_reports(sources=CORPUS):
    tree = Tree.from_sources(sources)
    return [
        layers(
            tree,
            rule="layers",
            groups={
                "api": ["app", "app.api.*"],
                "storage": ["app.storage.*"],
                "cli": ["app.cli.*"],
                "ghost": ["app.ghost.*"],
            },
            may_import={"api": ["storage"], "cli": ["api"], "storage": ["cli"]},
        ),
        imports(tree, rule="no httpx", within=["app.*"], forbid=["httpx"], fix="use the api client"),
        imports(tree, rule="pure", within=["app.storage.*"], only=["app.storage"], fix="keep storage pure"),
        sites(
            tree,
            literal(r"INSERT INTO events", label="insert"),
            rule="writers",
            fix="write through db.write",
            doors={"app.storage.db::write[insert]": Door(), "app.gone::f[insert]": Door()},
        ),
        sites(
            tree,
            call_to("rollback"),
            rule="rollback",
            fix="roll back through the door",
            allow=Allow(
                pin=5,
                entries={
                    "app.x::y[rollback]": Exempt("", count=2),
                    "app.storage.db::write[rollback]": Exempt("tolerated", count=2),
                },
            ),
        ),
        sites(tree, ref_to("db"), rule="refs", fix="", per="module", within=["app.cli.*"], exclude=["app.none"]),
        sites(tree, COMPUTED_IMPORT, rule="computed", fix="import literally"),
        Allow(pin=1, entries={"a": Exempt("x")}).check({"a": 3, "b": 2}, rule="ledger", fix="fix", doors={"c": Door()}),
    ]


def test_the_corpus_exercises_every_finding_kind():
    kinds = {f.kind for report in corpus_reports() for f in report.findings}
    assert kinds == set(KINDS)


def test_findings_come_in_report_order():
    """What the reader must fix first comes first: KINDS order, not alphabetical."""
    for report in corpus_reports():
        order = [KINDS.index(f.kind) for f in report.findings]
        assert order == sorted(order), report.render()


# Invariant 3.
def test_every_finding_says_where_and_how_to_fix_it():
    for report in corpus_reports():
        for finding in report.findings:
            assert finding.where.strip() and finding.fix.strip() and finding.detail.strip(), finding


# Invariant 4.
@pytest.mark.parametrize("seed", range(5))
def test_render_is_byte_identical_under_any_source_order(seed):
    baseline = [r.render() for r in corpus_reports()]
    items = list(CORPUS.items())
    random.Random(seed).shuffle(items)
    assert [r.render() for r in corpus_reports(dict(items))] == baseline
    assert [r.render() for r in corpus_reports(dict(reversed(list(CORPUS.items()))))] == baseline


# Invariant 5: every malformed input is loud.
def test_unreadable_input_is_loud():
    layers_report = corpus_reports()[0]
    assert layers_report.keys("UNPARSABLE") == {"app/cli/broken.py"}
    assert layers_report.keys("UNRESOLVABLE") == {"app.cli.up -> ...."}
    assert {"app.api::run[import_module]", "app.rogue::<module>[import_module]"} <= layers_report.keys("NEW")


# Invariant 6: the kit imports only the standard library, and never pytest.
def test_dogfood_the_kit_imports_only_the_standard_library():
    tree = Tree.load(REPO / "src" / "ratchets", repo=REPO)
    imports(
        tree,
        rule="stdlib only",
        within=["ratchets.*"],
        only=["ratchets"],
        kinds=ratchets.ALL,
        fix="ratchets is stdlib-only: it must never import pytest or the code it reads",
    ).check()


# Fix 9: surface() is cut, and the floor is Python 3.12.
def test_surface_is_not_in_v0_1_and_the_floor_is_3_12():
    assert not hasattr(ratchets, "surface")
    project = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
    assert project["requires-python"] == ">=3.12"


def test_public_surface_is_exactly_the_shipped_api():
    assert sorted(ratchets.__all__) == sorted(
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
