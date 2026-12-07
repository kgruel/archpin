"""The allowlist rules against their ports: same populations, and new and stale sites fail both."""

import pytest
import test_port_allowlists as port
from conftest import load_tree, originals
from siftd_keys import by_function

from ratchets import literal

CAUGHT = (AssertionError, pytest.fail.Exception)


def _declared(allow) -> set[tuple[str, str]]:
    """Port keys `module::scope[label]` as siftd's (path, function), via the tree's own paths."""
    out = set()
    for key in allow.entries:
        module, _, rest = key.partition("::")
        out.add((module, rest.partition("[")[0]))
    return out


def test_event_order_population_and_allowlist_are_siftds(siftd_root, tree):
    mod = originals(siftd_root, "test_event_order")["test_event_order"]
    theirs = mod.sites_by_function(mod.literal_matching(mod.ORDERS_BY_TIMESTAMP, "order-by-timestamp"))
    ours = by_function(siftd_root, tree.hits(literal(port.ORDERS_BY_TIMESTAMP, label="order-by-timestamp")))
    assert ours == theirs
    assert mod.ORDERS_BY_TIMESTAMP.pattern == port.ORDERS_BY_TIMESTAMP.pattern
    assert {key for key in ours} == set(mod.ALLOWLIST)
    # siftd's allowlist is keyed by site; the port also pins each site's count.
    assert {k.partition("::")[0] for k in port.ORDER_ALLOWLIST.entries} == {"siftd.api.search", "siftd.api.export"}


def test_index_sites_population_is_siftds(siftd_root, tree):
    mod = originals(siftd_root, "test_default_index_resolution")["test_default_index_resolution"]
    theirs = mod._sites()
    ours = set(by_function(siftd_root, tree.hits(port.names_the_configured_index)))
    assert ours == theirs == set(mod.SITES)
    assert len(port.INDEX_SITES.entries) == len(mod.SITES)


def test_pricing_population_is_siftds(siftd_root, tree):
    mod = originals(siftd_root, "test_price_resolution")["test_price_resolution"]
    theirs = mod.sites_by_function(mod.literal_matching(mod.PRICING_READ, "pricing-read"), exclude=mod.HOME)
    ours = by_function(siftd_root, tree.hits(literal(port.PRICING_READ, label="pricing-read"), exclude=[port.HOME]))
    assert ours == theirs and set(ours) == set(mod.PRICING_READS)


PLANTS = {
    "event order": (
        {"src/siftd/api/stats.py": "def _planted(c):\n    return c.execute('SELECT * FROM events ORDER BY timestamp')"},
        {"src/siftd/api/export.py": ("def export_elements(", "def export_tagged_elements(")},
    ),
    "configured index": (
        {
            "src/siftd/api/stats.py": "def _planted():\n    from siftd.paths import embeddings_db_path as idx\n    return idx()"
        },
        {"src/siftd/config.py": ('"embed.db_path"', '"embed.db_file"')},
    ),
    "pricing reads": (
        {"src/siftd/api/stats.py": "def _planted(c):\n    return c.execute('SELECT * FROM pricing')"},
        {"src/siftd/api/slice.py": ("FROM pricing", "FROM pricing_v2")},
    ),
}
ORIGINAL_NEW = {
    "event order": ("test_event_order", "test_no_sql_orders_events_by_timestamp_outside_the_allowlist"),
    "configured index": ("test_default_index_resolution", "test_every_site_naming_the_configured_index_is_declared"),
    "pricing reads": ("test_price_resolution", "test_pricing_reads_are_all_accounted_for"),
}
ORIGINAL_STALE = {
    "event order": ("test_event_order", "test_every_allowlisted_site_still_orders_by_timestamp"),
    "configured index": ("test_default_index_resolution", "test_every_declared_site_still_names_it"),
    "pricing reads": ("test_price_resolution", "test_every_listed_pricing_read_still_exists"),
}
PORTED = {
    "event order": port.test_no_sql_orders_events_by_timestamp_outside_the_allowlist,
    "configured index": port.test_every_site_naming_the_configured_index_is_declared,
    "pricing reads": port.test_pricing_reads_are_all_accounted_for,
}


@pytest.mark.parametrize("rule", sorted(PLANTS))
def test_a_new_site_fails_both(planted, rule):
    copy = planted(PLANTS[rule][0])
    module, test = ORIGINAL_NEW[rule]
    with pytest.raises(CAUGHT):
        getattr(originals(copy, module)[module], test)()
    with pytest.raises(AssertionError, match="NEW  siftd.api.stats::_planted"):
        PORTED[rule](load_tree(copy))


@pytest.mark.parametrize("rule", sorted(PLANTS))
def test_a_stale_entry_fails_both(planted, rule):
    copy = planted(PLANTS[rule][1])
    module, test = ORIGINAL_STALE[rule]
    with pytest.raises(CAUGHT):
        getattr(originals(copy, module)[module], test)()
    with pytest.raises(AssertionError, match="VANISHED|COUNT_DOWN"):
        PORTED[rule](load_tree(copy))
