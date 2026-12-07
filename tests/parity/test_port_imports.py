"""Port of siftd tests/architecture/test_imports.py (692be278) onto ratchets: the static rules.

Layered groups, the module graph is acyclic, adapters and ingestion never import httpx, and
sqlite3.connect lives in storage/ and the adapter SDK. (The fetch-registry test runs siftd code
and stays a plain test in siftd.)
"""

from graphlib import TopologicalSorter

from ratchets import Allow, Door, Exempt, Matcher, Tree, imports, layers, sites

# Architecture groups (layered, lowest -> highest), unchanged from siftd.
ALLOWED_DEPS: dict[str, list[str]] = {
    "domain": [],
    "utilities": [],
    "serialization": ["domain", "utilities"],
    "content": [],
    "storage": ["domain", "content", "utilities"],
    "embeddings": ["domain", "storage", "utilities"],
    "adapters": ["domain", "content", "utilities"],
    "fetch": ["domain", "utilities"],
    "ingestion": ["domain", "storage", "adapters", "content", "utilities"],
    "peek": ["domain", "adapters", "utilities"],
    "search": ["domain", "storage", "embeddings", "peek", "utilities"],
    "output": ["domain", "serialization", "utilities", "content"],
    "doctor": ["domain", "storage", "adapters", "embeddings", "output", "utilities"],
    "mcp": ["api", "domain", "serialization", "utilities"],
    "serve": ["domain", "serialization", "api", "output", "utilities"],  # output: html_routes formats fragments
    "api": [
        "domain",
        "storage",
        "search",
        "peek",
        "doctor",
        "ingestion",
        "embeddings",
        "content",
        "output",
        "adapters",
        "fetch",
        "utilities",
    ],
    "cli": ["api", "output", "utilities", "serve", "mcp", "doctor"],
}
# Top-level siftd module -> group. Each is a subtree; the package root alone is exactly `siftd`.
TOP_GROUPS: dict[str, str] = {
    "cli": "cli",
    "mcp": "mcp",
    "domain": "domain",
    "serialization": "serialization",
    "storage": "storage",
    "api": "api",
    "search": "search",
    "embeddings": "embeddings",
    "peek": "peek",
    "doctor": "doctor",
    "ingestion": "ingestion",
    "adapters": "adapters",
    "fetch": "fetch",
    "content": "content",
    "output": "output",
    "serve": "serve",
    "builtin_queries": "content",
    "backfill": "ingestion",
    "config": "utilities",
    "config_document": "utilities",
    "config_sync": "utilities",
    "pricing": "utilities",
    "credentials": "utilities",
    "paths": "utilities",
    "ids": "utilities",
    "math": "utilities",
    "model_names": "utilities",
    "git": "utilities",
    "plugin_discovery": "utilities",
    "skill_gen": "utilities",
    "dateparse": "utilities",
    "errors": "utilities",
    "safecall": "utilities",
}  # siftd's table also maps `tool_query`, which no longer exists; a pattern that matches nothing fails here.
GROUPS = {group: [f"siftd.{top}.*" for top, g in TOP_GROUPS.items() if g == group] for group in ALLOWED_DEPS}
GROUPS["api"].append("siftd")

# Imports no edge can describe. None reaches a siftd module the layers would forbid.
UNRESOLVED = Allow(
    pin=5,
    entries={
        "siftd.api.search::__getattr__[import_module]": Exempt("lazy re-export of a literal table of siftd modules"),
        "siftd.serve::require_serve[__import__]": Exempt("probes that the optional serve extras are installed"),
        "siftd.plugin_discovery::load_dropin_modules[spec_from_file_location]": Exempt("loads drop-in adapters"),
        "siftd.plugin_discovery::validate_dropin_module[spec_from_file_location]": Exempt("validates a drop-in"),
        "siftd.doctor.checks.drop_ins_valid::DropInsValidCheck._check_adapters[spec_from_file_location]": Exempt(
            "doctor loads each drop-in adapter to report whether it imports"
        ),
    },
)


def test_import_rules(tree: Tree):
    layers(tree, rule="layers", groups=GROUPS, may_import=ALLOWED_DEPS, unresolved=UNRESOLVED).check()


def test_runtime_modules_are_acyclic(tree: Tree):
    graph: dict[str, set[str]] = {m: set() for m in tree.modules}
    for edge in tree.edges():
        if edge.target in tree.modules and edge.target != edge.module:
            graph[edge.module].add(edge.target)
    tuple(TopologicalSorter(graph).static_order())


def test_adapters_and_ingestion_do_not_import_httpx(tree: Tree):
    imports(
        tree,
        rule="no httpx below the api",
        within=["siftd.adapters.*", "siftd.ingestion.*"],
        forbid=["httpx"],
        fix="adapters and ingestion read local files; fetching belongs to siftd.fetch",
    ).check()


def _sqlite3_connect(node, scope):
    func = getattr(node, "func", None)
    if getattr(func, "attr", None) != "connect" or getattr(getattr(func, "value", None), "id", None) != "sqlite3":
        return None
    first = node.args[0] if node.args else None
    return None if getattr(first, "value", None) == ":memory:" else "sqlite3.connect"


def test_no_sqlite3_connect_outside_storage(tree: Tree):
    # adapters/sdk.py's open_external_db reads *other tools'* databases and is the drop-in authoring
    # surface; routing it through storage would puncture the adapter boundary (adapters/README.md).
    sites(
        tree,
        Matcher(_sqlite3_connect, descend=True),
        rule="sqlite3.connect lives in storage",
        exclude=["siftd.storage.*"],
        doors={"siftd.adapters.sdk::open_external_db[sqlite3.connect]": Door()},
        fix="open databases with open_database() or open_embeddings_db()",
    ).check()
