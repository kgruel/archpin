# Pin your architecture with archpin

How-to steps for the common tasks. Semantics and caveats are in [DESIGN.md](../DESIGN.md). Signatures are in [api.md](api.md). `tests/test_docs.py` runs every fence marked `python runnable`.

A `Tree` is your package parsed once. A rule (`sites`, `imports`, `layers`) turns it into a population, a count per key. The rule holds that population exactly against your `Door`s and `Allow` ledger, and `Report.check()` raises with every finding.

## Build a tree

Pass the package directory, not `src/`, or every module name gains a `src.` prefix. Build the tree once per test module. Call the rules inside test functions.

```python runnable
from pathlib import Path

from archpin import Tree

for rel, text in {
    "src/app/__init__.py": "",
    "src/app/cli/__init__.py": "from app.api import search\n",
    "src/app/api/__init__.py": "",
    "src/app/api/search.py": "import sqlite3\n",
}.items():
    Path(rel).parent.mkdir(parents=True, exist_ok=True)
    Path(rel).write_text(text)

ROOT = Path.cwd()
TREE = Tree.load(ROOT / "src" / "app", repo=ROOT)
assert TREE.modules == {"app", "app.api", "app.api.search", "app.cli"}
assert [(e.module, e.target) for e in TREE.edges()] == [("app.api.search", "sqlite3"), ("app.cli", "app.api.search")]
```

Use `Tree.from_sources` for skeletons and planted violations. Two directories with the same name, such as several `tests/` packages, collide in `Tree.load`. Name the modules yourself with `Tree(files)`:

```python runnable
from archpin import Tree

tree = Tree([("web_tests.conftest", "web/tests/conftest.py", "x = 1\n"), ("cli_tests.conftest", "cli/tests/conftest.py", "")])
assert tree.modules == {"web_tests.conftest", "cli_tests.conftest"}
```

## Forbid an import

```python runnable
from archpin import ALL, Tree, imports

tree = Tree.from_sources(
    {
        "app/__init__.py": "",
        "app/storage.py": "",
        "app/cli.py": (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from app.storage import Row\n"
            "def run():\n"
            "    import sqlite3\n"
        ),
    }
)
kw = dict(rule="cli is thin", within=["app.cli"], forbid=["app.storage", "sqlite3"], fix="call app.api")
assert imports(tree, **kw).keys() == {"app.cli -> sqlite3"}  # lazy counts; TYPE_CHECKING does not
assert imports(tree, kinds=ALL, **kw).keys() == {"app.cli -> sqlite3", "app.cli -> app.storage"}
```

- To forbid an import at load time, pass `kinds=frozenset({"eager"})`.
- To let only some modules import X, select the package with `within=` and pass those modules as `exclude=`.
- To allow only a set of imports, use `only=`.
- To hold computed imports, pass `allow_computed=`. Without it, `forbid=` ignores them:

```python runnable
from archpin import Allow, Exempt, Tree, imports

tree = Tree.from_sources(
    {
        "app/__init__.py": "",
        "app/storage.py": "",
        "app/cli.py": "import importlib\ndef plugin(name):\n    return importlib.import_module(name)\n",
    }
)
kw = dict(rule="cli is thin", within=["app.cli"], forbid=["app.storage"], fix="call app.api")
assert imports(tree, **kw).findings == ()
assert imports(tree, allow_computed=Allow(), **kw).keys("NEW") == {"app.cli::plugin[import_module]"}

LOADERS = Allow(pin=1, entries={"app.cli::plugin[import_module]": Exempt("names come from the plugins table")})
imports(tree, allow_computed=LOADERS, **kw).check()
```

## Pin a layer order

```python runnable
from archpin import Allow, Exempt, Tree, layers

tree = Tree.from_sources(
    {
        "app/__init__.py": "",
        "app/core.py": "",
        "app/store.py": "from app import core\n",
        "app/api.py": "from app import store\n",
        "app/cli.py": "from app import api, store\n",
    }
)
GROUPS = {"core": ["app", "app.core"], "store": ["app.store"], "api": ["app.api"], "cli": ["app.cli"]}
MAY = {"core": [], "store": ["core"], "api": ["core", "store"], "cli": ["api"]}

assert layers(tree, rule="layers", groups=GROUPS, may_import=MAY).keys() == {"app.cli -> app.store"}

CLI_READS_STORE = Allow(pin=1, entries={"app.cli -> app.store": Exempt("status reads the cache; api has no read op")})
layers(tree, rule="layers", groups=GROUPS, may_import=MAY, allow=CLI_READS_STORE).check()
```

A first run on a real tree needs groups for every module, not only debt. Every ungrouped module is an `UNGROUPED` finding, and every computed import needs an entry in `allow_computed=`.

## Pin a single door

```python runnable
from archpin import Door, Tree, call_to, sites

SOURCES = {
    "app/__init__.py": "",
    "app/db.py": "import sqlite3\ndef connect(path):\n    return sqlite3.connect(path)\n",
    "app/report.py": "import sqlite3\ndef run():\n    return sqlite3.connect('report.db')\n",
}
DOORS = {"app.db::connect[connect]": Door("app.db owns the connection settings")}


def one_door(tree):
    return sites(tree, call_to("connect"), rule="one sqlite door", doors=DOORS, fix="open through app.db.connect")


assert one_door(Tree.from_sources(SOURCES)).keys("NEW") == {"app.report::run[connect]"}
gone = {**SOURCES, "app/db.py": "def connect(path):\n    raise NotImplementedError\n"}
assert one_door(Tree.from_sources(gone)).keys("MISSING_DOOR") == {"app.db::connect[connect]"}
```

## Pin debt that only shrinks

To bootstrap a ledger on an existing tree, print it from `Report.found` with every `why` blank. `BLANK_WHY` refuses it until a person writes the reason.

```python runnable
from archpin import Allow, Exempt, Tree, literal, sites

tree = Tree.from_sources(
    {
        "app/__init__.py": "",
        "app/export.py": (
            "def export(db):\n"
            "    db.run('SELECT * FROM e ORDER BY ts')\n"
            "    db.run('SELECT id FROM e ORDER BY ts DESC')\n"
        ),
        "app/feed.py": "def feed(db):\n    return db.run('SELECT * FROM e ORDER BY ts')\n",
    }
)


def event_order(allow=Allow()):
    return sites(
        tree,
        literal(r"ORDER BY ts", label="order-by-ts"),
        rule="event order",
        allow=allow,
        fix="order events with app.sql.event_order",
    )


found = event_order().found
print(f"Allow(pin={sum(found.values())}, entries={{")
for key, n in sorted(found.items()):
    print(f'    "{key}": Exempt("", count={n}),')  # blank on purpose
print("})")

EXPORT, FEED = "app.export::export[order-by-ts]", "app.feed::feed[order-by-ts]"
pasted = Allow(pin=3, entries={EXPORT: Exempt("", count=2), FEED: Exempt("")})
assert event_order(pasted).keys("BLANK_WHY") == {EXPORT, FEED}

ORDER_BY_TS = Allow(
    pin=3,
    entries={
        EXPORT: Exempt("exports are newest-first across records", count=2),
        FEED: Exempt("the feed predates event_order"),
    },
)
event_order(ORDER_BY_TS).check()
```

Declare a site found n times as `Exempt(why, count=n)`. The default `count=1` gives `COUNT_UP` and `PIN`. After you edit entries, take the pin from the next run's `PIN` finding.

## Write a matcher

A matcher receives every node and its `Scope`. It returns a label, several labels, or `None`. To confine a rule to one function, check `scope.qualname`, and anchor the rule with a `Door` on a site that must exist there. A rename of the function then reports `MISSING_DOOR` instead of passing silently.

```python runnable
import ast

from archpin import Door, Matcher, Tree, sites


def in_cmd_search(node, scope):
    if scope.module != "app.cli" or scope.qualname.partition(".")[0] != "cmd_search":
        return None
    if isinstance(node, ast.Attribute) and node.attr in {"catalog", "_connection"}:
        return f"attr:{node.attr}"
    if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "search":
        return "anchor"
    return None


def thin_search(cli_source):
    tree = Tree.from_sources({"app/__init__.py": "", "app/cli.py": cli_source})
    return sites(
        tree,
        Matcher(in_cmd_search, descend=True),
        rule="cmd_search goes through the service",
        doors={"app.cli::cmd_search[anchor]": Door("anchors the rule to cmd_search")},
        fix="call service.search",
    )


thin_search("def cmd_search(service, q):\n    return service.search(q)\n").check()
planted = "def cmd_search(service, q):\n    service.catalog.vacuum()\n    return service.search(q)\n"
assert thin_search(planted).keys() == {"app.cli::cmd_search[attr:catalog]"}
assert thin_search(planted.replace("cmd_search", "cmd_find")).keys("MISSING_DOOR") == {"app.cli::cmd_search[anchor]"}
```

Pass `descend=True` unless the matcher must stop at a match.

## Hold any population

`Allow.check` is the ledger on its own. Use it for anything you can count, such as edges you filter yourself, fixtures, or a grep over non-Python files.

```python runnable
from collections import Counter

from archpin import ALL, Allow, Tree


def private_reach(tree):
    own = {module.split(".")[0] for module in tree.modules}
    reach = Counter(
        f"{e.module} -> {e.target}"
        for e in tree.edges(ALL)
        if e.target.split(".")[0] not in own and any(part.startswith("_") for part in e.target.split(".")[1:])
    )
    return Allow().check(reach, rule="no private modules of dependencies", fix="use the dependency's public API")


tree = Tree.from_sources({"app/__init__.py": "", "app/vault.py": "import json\nfrom vendorlib._zstd import frame\n"})
assert private_reach(tree).keys("NEW") == {"app.vault -> vendorlib._zstd"}
```

Run one built-in rule on the same tree. `Allow.check` does not report `UNPARSABLE` (see [DESIGN.md](../DESIGN.md#diagnostics-and-computed-imports)).

## Test your rules

1. Call each rule on the real tree: `rule(TREE).check()`.
2. Plant one violation over a skeleton and assert the keys the plant adds, not that the skeleton is clean. A rule that carries `Exempt` debt reports every exemption `VANISHED` on a skeleton.

   ```python runnable
   from archpin import Report, Tree, imports


   def rule_cli_is_thin(tree: Tree) -> Report:
       return imports(tree, rule="cli is thin", within=["app.cli"], forbid=["app.storage"], fix="call app.api")


   SKELETON = {"app/__init__.py": "", "app/cli.py": "", "app/storage.py": ""}


   def added_keys(rule, base, plant):
       before = rule(Tree.from_sources(base)).keys()
       return rule(Tree.from_sources({**base, **plant})).keys() - before


   assert added_keys(rule_cli_is_thin, SKELETON, {"app/cli.py": "import app.storage\n"}) == {"app.cli -> app.storage"}
   ```

3. With several rules, assert that each plant fails its own rule and no other. This repository's test of the example suite in `examples/` does this.
4. Enumerate your rules, and fail on any rule that has no plant.
