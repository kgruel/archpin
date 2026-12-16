# Adopting archpin in an application

Semantics are in [DESIGN.md](../DESIGN.md). Signatures are in [api.md](api.md). Paths such as `_tree.py:N` are under
`src/archpin/`. `tests/test_docs.py` runs every fence marked `python runnable`, each in a fresh namespace with a
temporary working directory. The field evidence comes from two consumers: siftd, which uses archpin, and a second
application that has mapped its rules onto archpin but not adopted it (see Integration seams).

## The model

A `Tree` is your package parsed once with `ast.parse`. Nothing is imported or run. A rule (`sites`, `imports`, `layers`)
turns the tree into a population: a count per key, where a key is a location in the key grammar
(`module::qualname[label]`, `module -> imported`).

The rule holds that population exactly against what the test declares. `Door`s mark the places the subject must live.
`Exempt` entries in an `Allow` mark tolerated debt, and `pin` equals the sum of the debt counts. A difference in either
direction is a finding with a location and an edit, and `Report.check()` raises with all of them.

Nothing moves on its own. Growing debt takes two visible edits. Paying it down fails until the entry is lowered to
match. archpin makes location claims ("these 11 sites"), never run-time verdicts, so put each rule next to the property
or subprocess test that holds the verdict.

## Walkthrough

### 1. Install against the floor

archpin requires Python 3.12 (`pyproject.toml:9`). If your `requires-python` admits 3.11, a plain dev dependency fails
uv's universal resolution ("No solution found … archpin==0.1.0 depends on Python>=3.12"). Raise the project floor, or
declare `archpin; python_version >= '3.12'`. With the marker, the architecture module fails at collection on 3.11 unless
it calls `pytest.importorskip("archpin")`.

Run the gate on a Python at least as new as your newest syntax. `ast.parse` uses the running interpreter's grammar
(`_tree.py:239`), so 3.13 syntax is `UNPARSABLE` under 3.12.

### 2. Build one tree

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
TREE = Tree.load(ROOT / "src" / "app", repo=ROOT)  # the package directory, not src/
assert TREE.modules == {"app", "app.api", "app.api.search", "app.cli"}
assert [(e.module, e.target) for e in TREE.edges()] == [("app.api.search", "sqlite3"), ("app.cli", "app.api.search")]
assert TREE.lines()["src/app/cli/__init__.py"] == 1  # paths are relative to repo=

assert "src.app.cli" in Tree.load(ROOT / "src", repo=ROOT).modules  # loading src/ renames every module
```

Build the tree once per test module, at module scope. Call the rules inside test functions (see Cost). Use
`Tree.from_sources` for skeletons and planted violations. Same-named directories, such as several `tests/` packages or
flat `scripts/` folders, collide (`_tree.py:231-234`). Load them as separate trees, or name the modules with `Tree(files)`:

```python runnable
from pathlib import Path

from archpin import Tree, call_to, sites

for app in ("web", "cli"):
    Path(app, "tests").mkdir(parents=True)
    Path(app, "tests", "conftest.py").write_text("pytest_plugins = ['app.testing']\n")

files = [(f"{app}_tests.conftest", f"{app}/tests/conftest.py", Path(app, "tests", "conftest.py").read_bytes())
         for app in ("web", "cli")]  # fmt: skip
tree = Tree(files)
assert tree.modules == {"web_tests.conftest", "cli_tests.conftest"}
assert sites(tree, call_to("connect"), rule="r", fix="").examined == 2
```

### 3. Pin an import boundary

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

To forbid an import at load time, pass `kinds=frozenset({"eager"})`. That is the located half of a "never loaded" claim.
The subprocess test that holds the verdict stays.

To let only some modules import X, select everything else: `imports(tree, within=["app.*"], exclude=["app.classifier",
"app.embeddings"], forbid=["app.http_retry"], ...)`. An `exclude` pattern that matches nothing is a `DECLARATION`
(`_rules.py:41`). A `forbid` entry that matches nothing is not, so the rule checks nothing after `app.http_retry` is
renamed. Pin the name next to the rule: `assert "app.http_retry" in TREE.modules`.

`forbid=` does not see a computed import unless you ask for it:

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
assert imports(tree, **kw).findings == ()  # forbid= alone does not look at computed imports
assert imports(tree, unresolved=Allow(), **kw).keys("NEW") == {"app.cli::plugin[import_module]"}

LOADERS = Allow(pin=1, entries={"app.cli::plugin[import_module]": Exempt("names come from the plugins table")})
imports(tree, unresolved=LOADERS, **kw).check()
```

### 4. Pin a layer order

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

grown = Tree.from_sources({**{f"app/{m}.py": "" for m in GROUPS}, "app/__init__.py": "", "app/extra.py": ""})
assert layers(grown, rule="layers", groups=GROUPS, may_import=MAY).keys("UNGROUPED") == {"app.extra"}
```

`layers()` reports every ungrouped module, every edge into an ungrouped module of your own packages, and every computed
import (one under `if TYPE_CHECKING:` only when `kinds` includes `typing`). A first run on a real tree therefore needs groups, not only debt. Groups fitted to today's
graph pin less than they appear to: in the second application's probe, `scripts` could import every group but one.

### 5. Pin a single door

```python runnable
from archpin import Door, Tree, call_to, sites

SOURCES = {
    "app/__init__.py": "",
    "app/db.py": "import sqlite3\ndef connect(path):\n    return sqlite3.connect(path)\n",
    "app/report.py": "import sqlite3\ndef run():\n    return sqlite3.connect('report.db')\n",
    "app/sneaky.py": "from sqlite3 import connect as open_db\n",
}
DOORS = {"app.db::connect[connect]": Door()}


def one_door(tree):
    return sites(tree, call_to("connect"), rule="one sqlite door", doors=DOORS, fix="open through app.db.connect")


assert one_door(Tree.from_sources(SOURCES)).keys("NEW") == {
    "app.report::run[connect]",
    "app.sneaky::<module>[connect]",  # a rename is a site: calls through open_db cannot be seen
}
gone = {**SOURCES, "app/db.py": "def connect(path):\n    raise NotImplementedError\n"}
missing = next(f for f in one_door(Tree.from_sources(gone)).findings if f.kind == "MISSING_DOOR")
assert missing.key == "app.db::connect[connect]"
assert "if the owner moved" in missing.fix and "create it" in missing.fix  # a location, not a cause
```

`call_to("connect")` matches `.connect()` on any receiver. It matches by name and over-approximates on purpose
(DESIGN.md, Not in v0.1). If the receiver matters, check it in your own matcher (step 7).

### 6. Pin debt that only shrinks

Bootstrapping a ledger on an existing tree means declaring every key. The second application's probe counted about 130.
Print the ledger from `Report.found` with every `why` blank. `BLANK_WHY` then refuses it until a person writes the
reason:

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

Do not print `Exempt("TODO")`. `BLANK_WHY` fires only on an empty or whitespace `why` (`_ledger.py:155`), so a
placeholder ledger passes at once. The printer would then be the accept flag DESIGN.md rules out.

Declare a site found n times as `Exempt(why, count=n)`. The `NEW` fix names the count when n > 1. The default `count=1`
gives `COUNT_UP` and `PIN`:

```python runnable
from archpin import Allow, Exempt, Tree, call_to, sites

tree = Tree.from_sources({"app/__init__.py": "", "app/m.py": "def f():\n    go()\n    go()\n    go()\n"})
new = sites(tree, call_to("go"), rule="r", fix="use the door").findings[0]
assert new.kind == "NEW" and "declare Exempt(why=..., count=3) and raise pin 0 -> 3" in new.fix

followed = Allow(pin=3, entries={"app.m::f[go]": Exempt("legacy helper", count=3)})
sites(tree, call_to("go"), rule="r", fix="", allow=followed).check()

default_count = Allow(pin=3, entries={"app.m::f[go]": Exempt("legacy helper")})
kinds = {f.kind for f in sites(tree, call_to("go"), rule="r", fix="", allow=default_count).findings}
assert kinds == {"COUNT_UP", "PIN"}
```

Each fix computes its pin target from the declared pin alone (`_ledger.py:233`), so two `VANISHED` findings name
different targets. Make the entry edits, then take the pin from the next run's `PIN` finding.

Keys are scope-granular by default. Moving a literal from one function to another is `VANISHED` plus `NEW`. Pass
`per="module"` if that churn costs more than the exact location is worth.

### 7. Write a matcher

A matcher receives every node with its `Scope` (`module`, `path`, `qualname`, `source`, `is_docstring`). It returns a
label, several labels, or `None`.

To restrict a rule to one function, check `scope.qualname` in the matcher. That removes the `DECLARATION` guard: after
the function is renamed, no pattern is left to match nothing, and the rule passes in silence. Restore the guard with a
`Door` on a site that must exist in that function:

```python runnable
import ast

from archpin import Door, Matcher, Tree, sites


def in_cmd_search(node, scope):
    """Catalog access inside cmd_search, plus its call to service.search as the anchor."""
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
        doors={"app.cli::cmd_search[anchor]": Door()},
        fix="call service.search",
    )


thin_search("def cmd_search(service, q):\n    return service.search(q)\n").check()
planted = "def cmd_search(service, q):\n    service.catalog.vacuum()\n    return service.search(q)\n"
assert thin_search(planted).keys() == {"app.cli::cmd_search[attr:catalog]"}
renamed = planted.replace("cmd_search", "cmd_find")
assert thin_search(renamed).keys("MISSING_DOOR") == {"app.cli::cmd_search[anchor]"}  # not silence
```

Pass `descend=True` unless the matcher must stop at a match. A plain function stops there and hides a call nested in a
matched call's arguments (`_match.py:34-35`).

### 8. Hold any population

`Allow.check` is the ledger on its own. Use it for anything you can count: edges you filter yourself, fixtures, rows, or
a grep over non-Python files. This custom rule catches imports of private modules of dependencies:

```python runnable
from collections import Counter

from archpin import ALL, Allow, Tree, imports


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

# Allow.check reports no UNPARSABLE: a module that does not parse has no edges, so the custom rule is quiet.
broken = Tree.from_sources({"app/__init__.py": "", "app/vault.py": "from vendorlib._zstd import frame\ndef broken(:\n"})
assert private_reach(broken).findings == ()
stdlib_only = imports(broken, rule="stdlib only", within=["app.*"], only=["app"], fix="import the stdlib only")
assert stdlib_only.keys("UNPARSABLE") == {"app/vault.py"}
```

Run at least one built-in rule on every tree you build custom populations from. Every built-in rule reports `UNPARSABLE`
and `UNRESOLVABLE` (`_rules.py:15-16`), which keeps the suite loud.

## What you may rely on, and what stays your job

| archpin guarantees | Where | Your job |
|---|---|---|
| The checked code is parsed, never imported or run | DESIGN.md, Local invariants; `_tree.py:239`, `:278` | Run-time verdicts: transitive third-party loading, "no network under a lock", rebuild determinism |
| Counts are exact in both directions, and `pin` equals the sum of the debt counts | `_ledger.py:142-207`, `:209-268`; `tests/test_properties.py:740-950` | Writing each `why`, and deciding which invariants are real before they become gates |
| An unparsable source or an unresolvable relative import fails every built-in rule, and no allowlist can hold it | `_rules.py:15-16`; `tests/test_edges.py:220-241` | Running one built-in rule beside any `Allow.check` population (step 8) |
| A `within`/`exclude`/group pattern that matches nothing, or a selection that leaves nothing, is a `DECLARATION` | `_rules.py:23-52`, `:199-200`; `tests/test_edges.py:262-275` | `forbid=`/`only=` entries and matcher conditions (qualname, receiver) have no such guard. Pin the forbidden module's name (step 3). Anchor a matcher with a `Door` (step 7) |
| Every grammar field is walked, without recursion | `_tree.py:403-438`; `tests/test_edges.py:90-153`, `:244-255` | Nothing |
| Findings and keys do not depend on source order | `_ledger.py:110-111`; `_tree.py:261`; `tests/test_properties.py:629` | Nothing |
| The key grammar is stable, and changing it is a breaking change | DESIGN.md:75-85 | Read `findings`, `keys()` and `found`. Never parse `render()` |
| Renames of matched calls and of computed importers are sites | `_match.py:38-62`, `:103-117` | Binding resolution, meaning which object a local name refers to (siftd keeps its own) |
| Relative imports are resolved against the package | `_tree.py:366-381` | Imports that resolve through extra `sys.path` roots (flat `scripts/` layouts) |
| archpin writes nothing: no lock, baseline, cache or config file | DESIGN.md, On-disk formats; no write call in `src/` | Nothing |
| Not promised: thread safety (untested, undocumented) or a cost bound (see Cost). No method mutates a built tree, and it holds no lock | `_tree.py:219-332` | Sharing a tree across threads at your own risk |

## Integration seams in the two worked consumers

### siftd

siftd uses archpin in its tests and one script:

- Its architecture tests have eight rules: `layers`, door rules for `sqlite3.connect` and `painted.print_block`, three
  `imports(forbid=)` rules, and two custom matchers.
- A test-shape module holds test-suite populations (private reach, known failures, skips) with `Allow.check`. It reads
  `TREE.modules` and `TREE.edges()` to resolve re-exports.
- A size script reports `Tree.lines(code=True)` as advisory sizes.

siftd keeps these on its side of the seam:

- **Two lanes.** `VANISHED` and `COUNT_DOWN` are paid debt that waits for an owner edit. They warn by default and fail
  when an environment variable opts in. Every other kind blocks. This is governance: only the owner edits the gate.
  siftd keys the lanes on finding kind names (see ROADMAP.md, X2).
- **The test-suite reader.** It does its own `ast.parse` of `tests/`, plus import bindings. Binding resolution is
  outside archpin (DESIGN.md, Not in v0.1).
- **The teeth harness.** A skeleton, one planted violation per rule, and a test that every rule has one. It writes files
  to `tmp_path` and calls `Tree.load`. `Tree.from_sources` would do the same without the disk.
- **The dependency.** siftd depends on archpin through an editable path to a local checkout, not a published version.

### A second application (mapping only, not adopted)

A multi-platform application of ten pyprojects and 101 modules has a mapping that puts archpin in its test gate, with no
run-time role. Its fits:

- One `sites()` rule replaces its platform-name ratchet, which misses 8 sites and folds 11 more into 4 set entries.
- Door rules cover latch writes.
- One `layers()` call over its shared package gives three findings. It pins little for platform code because its groups
  were fitted to today's graph.

It keeps these on its side:

- Platform names derived from the platform modules on disk, not by import, and the matchers that use them.
- The verdicts, as tests:
  - the subprocess check that `mcp` is not loaded;
  - the field checks over its platform registry;
  - rebuild equivalence, which its contract tests already check;
  - AUTOINCREMENT burn, which the shared contract's record-by-record run catches for every platform but one. That
    platform has no contract test.
- The decision which invariants are real. Several proposed ledgers encode rules no project document states, such as
  "capture never opens the projection", which one of its design documents contradicts.
- The prerequisites, which archpin cannot remove:
  - **Python 3.12.**
  - **Platforms packaged as `<app>_<platform>`.** Until then, the flat `scripts/` directories collide in `Tree.load`,
    and `from _common import x` resolves as an external module.
- A `pytest11` entry point for the hermetic plugin. It removes the need for an "every test package has `pytest_plugins`"
  door rule.

## Pitfalls

Each row is reproduced against the source it cites. Steps 2, 6 and 7 cover three more: same-named directories, a
placeholder `why`, and a qualname check that survives a rename.

| Pitfall | Evidence | Do instead |
|---|---|---|
| `imports()` and `layers()` default to `RUNTIME`, which omits `TYPE_CHECKING` imports. `only=` admits the standard library unless `stdlib=False` | `_rules.py:120-121`, `:163`, `:183`; a parity replay of a strict import checker passes `kinds=ALL` and `stdlib=False` | State both when you port a strict checker |
| `only=["pkg"]` admits every module below `pkg`, private ones included. Listing submodules instead reports each root re-export as `pkg.Name` | `_rules.py:108-109`, `:156-157` | List the public modules and every root name used |
| `literal()` skips only docstrings, so a substring pattern also counts print and help text | `_match.py:73-77`; the second application's platform-name pattern also matched its CLI's print and help text | Anchor the pattern (`^twitter$`), or exempt the site |

## Testing an integration

1. **The real tree.** One `test_<rule>` per rule calls `rule(TREE).check()`, or a lane wrapper such as siftd's.
2. **Teeth.** Plant one violation over a skeleton with `Tree.from_sources` and assert the key the plant *adds*. Do not
   assert that the skeleton is clean. A rule that carries `Exempt` debt reports every exemption `VANISHED` on a
   skeleton.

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

3. **One owner per plant.** With several rules, assert that each plant fails its own rule and no other.
   `tests/test_example_painted.py:113-118` does this for eleven rules.
4. **Every rule has a plant.** Enumerate the rules and fail on any without a plant. siftd takes every `rule_<name>` in
   module globals.

## Cost

Import edges are computed once, when the tree is built (`_tree.py:258-261`), so `imports(forbid=)` is nearly free.
`sites()` walks its selection on every call (`_tree.py:310-332`). `layers()`, and `imports()` given `only=` or
`unresolved=`, walk again for computed imports (`_rules.py:73`). Nothing is cached between calls.

| Tree | Build | Per `sites()` call | Source |
|---|---|---|---|
| Second application, 101 modules, 21,927 code lines | 0.44-0.56 s | 0.21-0.22 s | measured during its mapping |
| siftd, 40 modules, 11,673 code lines | 0.25-0.71 s | 0.12-0.16 s | two runs, 2026-12-10 and 2026-12-11, Python 3.12; `imports(forbid=)` 0.001 s |

Under pytest-xdist every worker imports every test module, so a module-level `TREE` is built once per worker. Rules
called inside test functions run once in total. Rules called at module level run once per worker. No consumer has set a
budget. A one-pass scan is deferred (ROADMAP.md, Later).

## Not here, and where it lives instead

| Need | Why not archpin | Where it lives |
|---|---|---|
| Scanning `.md`, `.toml` or `.sh` files | Non-Python scans are a non-goal (DESIGN.md:114) | Your grep, held by `Allow.check` |
| Import binding and alias resolution | DESIGN.md:109. The miss cited for the second application is a `with` binding, which the proposal excluded | siftd's binding reader; matchers that check receivers |
| A reader of test-suite shape | Only one repo has it | siftd's test-suite reader |
| Review lanes (pending owner edit vs blocking) | One consumer, and the semantics are governance. Deferred (ROADMAP.md, Later) | siftd's lane code |
| "No network call while a lock is held" | A run-time verdict | A transport handler that asserts the locks are free |
| "`mcp` is never loaded" | A static rule cannot see transitive loading | A subprocess test, with the `kinds={"eager"}` rule as its located half |
| Rebuild determinism, AUTOINCREMENT burn | Behavioural | The consumer's rebuild-equivalence and record-by-record contract tests |
| Relation-value dataflow | Dataflow | A declared registry plus a property |
| Runtime `__all__` checks | DESIGN.md:114 | A runtime test |
| Line-count caps | DESIGN.md:113 | An advisory report on `Tree.lines(code=True)`, as siftd's size script does |
| A module-cycle rule | DESIGN.md:112 | `graphlib.TopologicalSorter` over `tree.edges()` |
| Surface parameter parity across CLI, REST and MCP | The duplication is the bug | One declaration that generates all three surfaces |
