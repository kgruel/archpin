"""test_imports.py against its port: same graph, same groups, same verdicts on planted copies."""

import re
from graphlib import CycleError

import pytest
import test_port_imports as port
from conftest import load_tree, originals
from siftd_keys import rel

from ratchets import COMPUTED_IMPORT, Matcher, layers, sites

CAUGHT = (AssertionError, pytest.fail.Exception)


def test_the_module_graph_is_siftds_own(siftd_root, tree):
    graph = originals(siftd_root, "import_graph")["import_graph"].dependency_graph()
    ours: dict[str, set[str]] = {m: set() for m in tree.modules}
    for edge in tree.edges(frozenset({"eager", "lazy"})):
        if edge.target.split(".")[0] == "siftd" and edge.target != edge.module:
            ours[edge.module].add(edge.target)
    assert ours == graph
    # Approved difference: ratchets also sees literal dynamic imports. siftd has none.
    assert [e for e in tree.edges() if e.kind == "dynamic"] == []


def test_every_cross_group_edge_has_the_same_groups(siftd_root, tree):
    """With nothing allowed, every cross-group edge is a finding naming both groups; compare to siftd."""
    mod = originals(siftd_root, "test_imports")["test_imports"]
    graph = originals(siftd_root, "import_graph")["import_graph"].dependency_graph()
    theirs = set()
    for source, targets in graph.items():
        for target in targets:
            sg, tg = mod.group_for_module(source), mod.group_for_module(target)
            assert sg is not None and tg is not None
            if sg != tg:
                theirs.add((source, target, sg, tg))
    report = layers(tree, rule="nothing allowed", groups=port.GROUPS, may_import={}, unresolved=port.UNRESOLVED)
    ours = set()
    for finding in report.findings:
        assert finding.kind == "NEW", finding
        source, target = finding.key.split(" -> ")
        groups = re.search(r"; (\w+) -> (\w+);", finding.detail)
        assert groups is not None, finding.detail
        sg, tg = groups.groups()
        ours.add((source, target, sg, tg))
    assert ours == theirs and len(ours) > 100


def test_the_group_table_is_siftds_less_its_stale_entry(siftd_root, tree):
    mod = originals(siftd_root, "test_imports")["test_imports"]
    assert mod.ALLOWED_DEPS == port.ALLOWED_DEPS
    # Approved difference: siftd maps `tool_query`, which names no module; ratchets fails a pattern
    # that matches nothing, so the port drops it.
    assert {**port.TOP_GROUPS, "tool_query": "utilities"} == {**mod.MODULE_GROUPS, "cli": "cli"}
    assert not any(m == "siftd.tool_query" or m.startswith("siftd.tool_query.") for m in tree.modules)


def test_sqlite3_connect_population_is_siftds(siftd_root, tree):
    mod = originals(siftd_root, "test_imports")["test_imports"]
    src = siftd_root / "src" / "siftd"
    theirs = {
        (rel(p.relative_to(siftd_root).as_posix()), line)
        for p in sorted(src.rglob("*.py"))
        for line, _ in mod.find_sqlite3_connect_calls(p)
    }
    hits = tree.hits(Matcher(port._sqlite3_connect, descend=True))
    assert {(rel(h.path), h.line) for h in hits} == theirs and len(theirs) > 5


PLANTS = {
    "storage reaches up into api": {
        "src/siftd/storage/sql_helpers.py": "def _planted():\n    from siftd.api import search"
    },
    "relative reach up": {"src/siftd/storage/sql_helpers.py": "def _planted():\n    from ..api import search"},
    "a new top-level module": {"src/siftd/rogue.py": "from siftd import paths"},
}


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_a_planted_layer_violation_fails_both(planted, plant):
    copy = planted(PLANTS[plant])
    mod = originals(copy, "test_imports")["test_imports"]
    with pytest.raises(CAUGHT):
        mod.test_import_rules()
    report = layers(
        load_tree(copy), rule="layers", groups=port.GROUPS, may_import=port.ALLOWED_DEPS, unresolved=port.UNRESOLVED
    )
    expected = (
        {"siftd.rogue"} if plant == "a new top-level module" else {"siftd.storage.sql_helpers -> siftd.api.search"}
    )
    assert report.keys() == expected


def test_the_root_package_is_exact_so_a_new_module_is_not_absorbed(planted):
    """Fix 1 on siftd: under longest-prefix grouping, `siftd` in api would have absorbed siftd.rogue."""
    tree = load_tree(planted(PLANTS["a new top-level module"]))
    as_prefix = {**port.GROUPS, "api": [*port.GROUPS["api"][:-1], "siftd.*"]}
    absorbed = layers(tree, rule="prefix", groups=as_prefix, may_import=port.ALLOWED_DEPS, unresolved=port.UNRESOLVED)
    assert absorbed.findings == ()  # the hole the review named
    assert layers(
        tree, rule="exact", groups=port.GROUPS, may_import=port.ALLOWED_DEPS, unresolved=port.UNRESOLVED
    ).keys("UNGROUPED") == {"siftd.rogue"}


def test_a_planted_module_cycle_fails_both(planted):
    copy = planted(
        {
            "src/siftd/math.py": "def _planted():\n    from siftd import ids",
            "src/siftd/ids.py": "def _planted():\n    from siftd import math",
        }
    )
    with pytest.raises(CycleError):
        originals(copy, "test_imports")["test_imports"].test_runtime_modules_and_allowed_layers_are_acyclic()
    with pytest.raises(CycleError):
        port.test_runtime_modules_are_acyclic(load_tree(copy))


def test_planted_httpx_and_sqlite3_fail_both(planted):
    copy = planted(
        {
            "src/siftd/adapters/sdk.py": "def _planted():\n    import httpx",
            "src/siftd/api/stats.py": "def _planted(p):\n    import sqlite3\n    return sqlite3.connect(p)",
        }
    )
    mod = originals(copy, "test_imports")["test_imports"]
    for original in (mod.test_adapters_and_ingestion_do_not_import_httpx, mod.test_no_sqlite3_connect_outside_storage):
        with pytest.raises(CAUGHT):
            original()
    tree = load_tree(copy)
    for ported in (port.test_adapters_and_ingestion_do_not_import_httpx, port.test_no_sqlite3_connect_outside_storage):
        with pytest.raises(AssertionError):
            ported(tree)


def test_unresolved_imports_are_the_five_siftd_leaves_outside_its_graph(tree):
    """Approved difference: siftd's graph skips these silently (import_graph.py:5-6); layers() requires them."""
    report = sites(tree, COMPUTED_IMPORT, rule="computed", fix="", allow=port.UNRESOLVED)
    assert report.findings == () and len(report.found) == 5
