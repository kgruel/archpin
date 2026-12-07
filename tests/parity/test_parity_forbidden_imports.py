"""The forbidden-import tests against their port.

Population: every import of a siftd module from cli/ and serve/. siftd's walker sees the absolute
ones; ratchets sees those and the relative ones. The relative imports are the whole difference,
and that difference is the bug the review confirmed (four walkers keyed on `node.module`).
"""

import ast

import pytest
import test_port_forbidden_imports as port
from conftest import load_tree, originals
from siftd_keys import rel

from ratchets import ALL, imports

CAUGHT = (AssertionError, pytest.fail.Exception)
SUBDIRS = ("cli", "serve")


def _relative_import_lines(path) -> set[int]:
    return {n.lineno for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.ImportFrom) and n.level}


def test_siftds_population_is_ours_less_exactly_the_relative_imports(siftd_root, tree):
    hard = originals(siftd_root, "test_hard_rules")["test_hard_rules"]
    src = siftd_root / "src" / "siftd"
    found = hard.TestServeRouteBoundary._find_forbidden_imports(
        src, subdirs=SUBDIRS, forbidden_prefix="siftd", suppress_comment="arch: allow-never-written"
    )
    theirs = {(line.split(":")[0], int(line.split(":")[1])) for line in found}
    ours = {
        (e.path, e.line)
        for e in tree.edges(ALL)
        if e.target.split(".")[0] == "siftd" and rel(e.path).split("/")[0] in SUBDIRS
    }
    assert theirs <= ours and len(theirs) > 50
    relative = {
        (p.relative_to(siftd_root).as_posix(), line)
        for sub in SUBDIRS
        for p in (src / sub).rglob("*.py")
        for line in _relative_import_lines(p)
    }
    assert ours - theirs == relative & ours


def test_no_suppression_comment_is_in_use(siftd_root):
    src = siftd_root / "src" / "siftd"
    assert not [p for p in src.rglob("*.py") if "arch: allow" in p.read_text()]


ORIGINAL = {
    "cli does not import storage": "test_cli_no_direct_storage_import",
    "serve does not import storage": "test_serve_no_direct_storage_import",
    "cli and serve do not import siftd.search": "test_cli_and_serve_no_direct_search_import",
    "cli does not import embeddings": "test_cli_no_direct_embeddings_import",
    "the package root does not import storage": "test_package_root_no_direct_storage_import",
    "html routes use the api layer": "test_html_routes_use_api_layer",
}
ABSOLUTE = {
    "cli does not import storage": ("src/siftd/cli/query.py", "def _p():\n    from siftd.storage import sqlite"),
    "serve does not import storage": ("src/siftd/serve/app.py", "def _p():\n    import siftd.storage.sqlite"),
    "cli and serve do not import siftd.search": ("src/siftd/serve/routes.py", "from siftd.search import hybrid"),
    "cli does not import embeddings": ("src/siftd/cli/query.py", "from siftd.embeddings import base"),
    "the package root does not import storage": ("src/siftd/__init__.py", "from siftd.storage import sqlite"),
    "html routes use the api layer": ("src/siftd/serve/html_routes.py", "from siftd.peek import scanner"),
}
RELATIVE = {
    "cli does not import storage": ("src/siftd/cli/query.py", "def _p():\n    from ..storage import sqlite"),
    "serve does not import storage": ("src/siftd/serve/app.py", "from ..storage.sqlite import open_database"),
    "cli and serve do not import siftd.search": ("src/siftd/cli/query.py", "from .. import search"),
    "cli does not import embeddings": ("src/siftd/cli/query.py", "from ..embeddings import base"),
    "the package root does not import storage": ("src/siftd/__init__.py", "from .storage import sqlite"),
    "html routes use the api layer": ("src/siftd/serve/html_routes.py", "from ..peek import scanner"),
}


def _port_findings(copy, rule):
    within, forbid, fix = port.FORBIDDEN[rule]
    return imports(load_tree(copy), rule=rule, within=within, forbid=forbid, kinds=ALL, fix=fix).findings


@pytest.mark.parametrize("rule", sorted(ORIGINAL))
def test_an_absolute_plant_fails_both(planted, rule):
    path, line = ABSOLUTE[rule]
    copy = planted({path: line})
    hard = originals(copy, "test_hard_rules")["test_hard_rules"]
    with pytest.raises(CAUGHT):
        getattr(hard.TestServeRouteBoundary(), ORIGINAL[rule])(copy / "src" / "siftd")
    assert _port_findings(copy, rule)


@pytest.mark.parametrize("rule", sorted(ORIGINAL))
def test_a_relative_plant_fails_the_port_and_passes_the_original(planted, rule):
    """Approved difference (review fact check 3): siftd's walkers miss relative imports."""
    path, line = RELATIVE[rule]
    copy = planted({path: line})
    hard = originals(copy, "test_hard_rules")["test_hard_rules"]
    getattr(hard.TestServeRouteBoundary(), ORIGINAL[rule])(copy / "src" / "siftd")
    assert _port_findings(copy, rule)
