from typing import NamedTuple

import pytest

from archpin import ALL, Tree, imports

API = "go through siftd.api, which owns connection lifecycle, retries and the Operation IR"


class Forbid(NamedTuple):
    within: list[str]
    forbid: list[str]
    fix: str


FORBIDDEN = {
    "html routes use the api layer": Forbid(
        ["siftd.serve.html_routes"],
        [
            f"siftd.{top}"
            for top in ("storage", "peek", "search", "embeddings", "adapters", "ingestion", "doctor", "content")
        ],
        "html_routes is a thin controller: call siftd.api functions",
    ),
    "cli and serve do not import siftd.search": Forbid(
        ["siftd.cli.*", "siftd.serve.*"],
        ["siftd.search"],
        "use siftd.api.search, the public boundary",
    ),
    "cli does not import storage": Forbid(["siftd.cli.*"], ["siftd.storage"], API),
    "serve does not import storage": Forbid(["siftd.serve.*"], ["siftd.storage"], API),
    "cli does not import embeddings": Forbid(
        ["siftd.cli.*"],
        ["siftd.embeddings"],
        API + "; embeddings is an optional extra",
    ),
    "the package root does not import storage": Forbid(["siftd"], ["siftd.storage"], "re-export from siftd.api"),
}


@pytest.mark.parametrize("rule", sorted(FORBIDDEN))
def test_forbidden_imports(tree: Tree, rule: str):
    spec = FORBIDDEN[rule]
    imports(tree, rule=rule, within=spec.within, forbid=spec.forbid, kinds=ALL, fix=spec.fix).check()
