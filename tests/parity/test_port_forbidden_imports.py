"""Port of the forbidden-import tests in siftd test_hard_rules.py (TestServeRouteBoundary, 692be278).

siftd's walkers read `node.module`, so a relative import (`from ..storage import x`) was invisible
to all of them; ratchets resolves it. The `# arch: allow-*` suppression comments (used at zero
sites) are gone: a legitimate exception is an Exempt with its reason.
"""

import pytest

from ratchets import ALL, Tree, imports

API = "go through siftd.api, which owns connection lifecycle, retries and the Operation IR"

FORBIDDEN = {
    # rule: (modules, forbidden imports, fix)
    "html routes use the api layer": (
        ["siftd.serve.html_routes"],
        [
            f"siftd.{top}"
            for top in ("storage", "peek", "search", "embeddings", "adapters", "ingestion", "doctor", "content")
        ],
        "html_routes is a thin controller: call siftd.api functions",
    ),
    "cli and serve do not import siftd.search": (
        ["siftd.cli.*", "siftd.serve.*"],
        ["siftd.search"],
        "use siftd.api.search, the public boundary",
    ),
    "cli does not import storage": (["siftd.cli.*"], ["siftd.storage"], API),
    "serve does not import storage": (["siftd.serve.*"], ["siftd.storage"], API),
    "cli does not import embeddings": (
        ["siftd.cli.*"],
        ["siftd.embeddings"],
        API + "; embeddings is an optional extra",
    ),
    "the package root does not import storage": (["siftd"], ["siftd.storage"], "re-export from siftd.api"),
}


@pytest.mark.parametrize("rule", sorted(FORBIDDEN))
def test_forbidden_imports(tree: Tree, rule: str):
    within, forbid, fix = FORBIDDEN[rule]
    imports(tree, rule=rule, within=within, forbid=forbid, kinds=ALL, fix=fix).check()
