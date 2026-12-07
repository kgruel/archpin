"""Ports of three shrink-only allowlist rules (siftd 692be278): test_event_order.py,
test_default_index_resolution.py and test_price_resolution.py's SQL half.

Each holds a population of sites against reasoned exemptions. ratchets fails a new site, a site
that vanished (staleness), a count that moved, and a pin that does not equal the counts' sum, so
siftd's separate stale-entry and only-shrinks tests dissolve into the one check.
"""

import ast
import re

from ratchets import Allow, Exempt, Scope, Tree, literal, literal_text, sites

# --- One definition of event order (test_event_order.py) ---------------------------------------
# `ORDER BY [alias.]timestamp`, also as a later key (`ORDER BY a.conversation_id, a.timestamp`).
ORDERS_BY_TIMESTAMP = re.compile(
    r"ORDER\s+BY\s+(?:[\w.]+(?:\s+(?:ASC|DESC))?\s*,\s*)*(?:\w+\.)?timestamp\b",
    re.IGNORECASE,
)
ORDER_ALLOWLIST = Allow(
    pin=4,
    entries={
        "siftd.api.search::enumerate_tagged[order-by-timestamp]": Exempt(
            "Most-recently-tagged events and blocks across every conversation, newest first, capped by LIMIT: "
            "recency of the event, not position within a conversation.",
            count=2,
        ),
        "siftd.api.export::export_elements[order-by-timestamp]": Exempt(
            "Tagged elements across conversations, newest first. Same recency question as the search sibling; "
            "the export re-sorts them by timestamp afterwards.",
            count=2,
        ),
    },
)


def test_no_sql_orders_events_by_timestamp_outside_the_allowlist(tree: Tree):
    sites(
        tree,
        literal(ORDERS_BY_TIMESTAMP, label="order-by-timestamp"),
        rule="event order",
        allow=ORDER_ALLOWLIST,
        fix="order within a conversation with siftd.storage.sql_helpers.event_order (ORDER BY) or event_key "
        "(position predicates) so every reader agrees on a tie",
    ).check()


# --- The configured embeddings index is reached through the pairing resolver ---------------------
NAME = "embeddings_db_path"
LITERALS = ("embeddings.db", "embed.db_path")


def names_the_configured_index(node: ast.AST, scope: Scope) -> str | None:
    if isinstance(node, ast.alias) and node.name == NAME or isinstance(node, ast.Name) and node.id == NAME:
        return NAME
    if isinstance(node, ast.Attribute) and node.attr == NAME:
        return NAME
    text = None if scope.is_docstring(node) else literal_text(node)
    return text if text in LITERALS else None


INDEX_SITES = Allow(
    pin=7,
    entries={
        "siftd.paths::embeddings_db_path[embeddings.db]": Exempt("Defines the configured index's path."),
        "siftd.paths::resolve_embed_db[embeddings_db_path]": Exempt(
            "The door: the configured index only for the configured database."
        ),
        "siftd.config::<module>[embed.db_path]": Exempt("Declares the `embed.db_path` key for `siftd config`."),
        "siftd.embeddings.egress::egress_notice_pending[embeddings_db_path]": Exempt(
            "Where the first-egress disclosure flag is read when a caller names no index; every caller in src "
            "passes the index it resolved. Reads no vectors.",
            count=2,
        ),
        "siftd.embeddings.egress::mark_egress_notified_default[embeddings_db_path]": Exempt(
            "Where that flag is written when a caller names no index; every caller in src passes one.", count=2
        ),
    },
)


def test_every_site_naming_the_configured_index_is_declared(tree: Tree):
    sites(
        tree,
        names_the_configured_index,
        rule="configured index",
        allow=INDEX_SITES,
        fix="resolve the index paired with the database you were given: siftd.paths.resolve_embed_db(db), or "
        "siftd.api.search.semantic_index(db) to also ask whether embeddings are enabled",
    ).check()


# --- Which price a response gets is decided in one place (test_price_resolution.py) -------------
PRICING_READ = re.compile(r"\b(?:FROM|JOIN)\s+pricing\b", re.IGNORECASE)
HOME = "siftd.storage.sql_helpers"
PRICING_READS = Allow(
    pin=4,
    entries={
        "siftd.storage.usage_rollup::rebuild_usage_by_conv_model[pricing-read]": Exempt(
            "The v9-era branch, frozen so the v9 migration's cost-parity assertion compares like with like."
        ),
        "siftd.storage.sqlite::_migrate_v11_pricing_reference[pricing-read]": Exempt(
            "Asserts the reprojection corrected each reference row; it reads rows by (model, provider) name."
        ),
        "siftd.storage.sqlite::get_priced_models_without_provenance[pricing-read]": Exempt(
            "Lists price rows with no provenance for models in use; it resolves no response's price."
        ),
        "siftd.api.slice::_populate_slice[pricing-read]": Exempt(
            "Copies the price rows of the copied models and providers; the providers it copies are the rule's inputs."
        ),
    },
)


def test_pricing_reads_are_all_accounted_for(tree: Tree):
    sites(
        tree,
        literal(PRICING_READ, label="pricing-read"),
        rule="pricing reads",
        exclude=[HOME],
        allow=PRICING_READS,
        fix="join through siftd.storage.sql_helpers.price_join_sql, or read usage_by_conv_model.cost",
    ).check()


def test_the_home_still_holds_the_rule(tree: Tree):
    home = sites(tree, literal(PRICING_READ, label="pricing-read"), rule="pricing home", within=[HOME], fix="").found
    assert set(home) == {f"{HOME}::price_provider_id_sql[pricing-read]", f"{HOME}::price_join_sql[pricing-read]"}
