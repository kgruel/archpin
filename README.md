# archpin

AST-based architecture invariants and exact shrink-only debt pins for Python packages, written as ordinary tests.

A rule states where something lives — "every site that decodes vectors goes through one loader", "the CLI never imports storage", "every module belongs to a layer" — and holds the actual population in source code against what the test declares. `archpin` parses the package once with `ast.parse` and never imports or runs the code it checks.

## Why `archpin`

- **Pure static parsing, zero dependencies:** Parses every `.py` file once via `ast.parse` (honoring PEP 263 encodings) without importing or executing your package, using only the Python standard library.
- **Permanent owners separated from debt:** Intentional single-door owners (`Door`, passed via `doors=`) stay distinct from tolerated debt (`Exempt`, inside `Allow`). Doors never inflate the debt pin, and a vanished door fails as `MISSING_DOOR`, so a rule cannot lose its owner silently.
- **Exact shrink-only debt ledger:** Every `Allow` carries a `pin` equal to the sum of its `Exempt.count` values. Adding or growing debt requires a visible two-edit diff (entry plus pin), while shrinking or removing a site fails until the entry and pin move down with it.
- **Ordinary test functions, no config files:** `Report.check()` raises `AssertionError` with every finding and its fix instruction rendered. No TOML config, no baseline files, and no test-runner lock-in.

## Install

Requires Python 3.12 or newer. Zero runtime dependencies.

```bash
uv add --dev archpin
```

Or with `pip`:

```bash
pip install archpin
```

## Quickstart

```python
from pathlib import Path

from archpin import Allow, Door, Exempt, Tree, call_to, imports, layers, literal, sites

ROOT = Path(__file__).resolve().parents[1]
TREE = Tree.load(ROOT / "src" / "app", repo=ROOT)


def test_one_decoder():
    sites(
        TREE,
        call_to("frombuffer"),
        rule="one vector decoder",
        doors={"app.storage.vectors::load[frombuffer]": Door()},
        fix="read vectors through app.storage.vectors.load",
    ).check()


def test_cli_does_not_import_storage():
    imports(
        TREE,
        rule="cli is thin",
        within=["app.cli.*"],
        forbid=["app.storage"],
        fix="call app.api",
    ).check()


def test_layers():
    layers(
        TREE,
        rule="layers",
        groups={"cli": ["app.cli.*"], "api": ["app", "app.api.*"], "storage": ["app.storage.*"]},
        may_import={"cli": ["api"], "api": ["storage"], "storage": []},
    ).check()


ORDER_BY_TIME = Allow(
    pin=2,
    entries={
        "app.api.export::export[order-by-time]": Exempt("Newest first across records.", count=2),
    },
)


def test_event_order():
    sites(
        TREE,
        literal(r"ORDER BY timestamp", label="order-by-time"),
        rule="event order",
        allow=ORDER_BY_TIME,
        fix="order events with app.storage.sql.event_order",
    ).check()
```

`Report.check()` raises `AssertionError` with every finding rendered. Tests need nothing from `pytest` and run under any test runner. When a tracked site shrinks, the test fails until the count and pin follow it down (here on a seven-module tree):

```text
archpin 'event order': 1 finding (examined 7)
  COUNT_DOWN  app.api.export::export[order-by-time]
    at: src/app/api/export.py:2
    declared 2, found 1
    fix: lower count 2 -> 1 and pin 2 -> 1
```

## Key grammar

Allowlists and doors address sites using deterministic keys:

| Rule | Key | Example |
|---|---|---|
| `sites()` | `module::qualname[label]` | `app.storage.vectors::Cache.load[frombuffer]` |
| `sites(per="module")` | `module[label]` | `app.cli.main[frozen]` |
| `imports()` | `module -> imported` | `app.cli.query -> app.storage` |
| `layers()` | `module -> target module` | `app.cli.query -> app.storage.sqlite` |
| computed imports | `module::qualname[function]` | `app.serve::require[__import__]` |

## Public API

| Name | What it is |
|---|---|
| `Tree.load(*packages, repo=)` | Parses every `.py` file under each package directory (PEP 263 coding cookie, else UTF-8). Paths are kept relative to `repo`. |
| `Tree.from_sources({path: text})` | Builds a tree from in-memory source text keyed by POSIX paths relative to the import root. |
| `Tree(files)` | Builds a tree from `(module, path, source)` triples, naming each module yourself. Use it when same-named directories, such as several `tests/` packages, would collide in `Tree.load`. |
| `Tree.modules`, `Tree.lines(code=False)`, `Tree.edges(kinds=RUNTIME)`, `Tree.hits(match, within=, exclude=)` | Parsed module names, physical or code line counts, classified import edges, and scoped matcher hits. |
| `Edge`, `Hit`, `Scope`, `Kind`, `RUNTIME`, `ALL` | Edge and hit records, matcher scope metadata, and import kinds (`eager`, `lazy`, `typing`, `dynamic`; `RUNTIME` omits `typing`). |
| `sites(tree, match, *, rule, fix, allow=, doors=, per=, within=, exclude=)` | Counts every site that `match` labels and holds exact counts against `doors` and `allow`. |
| `imports(tree, *, rule, within, fix, forbid=, only=, stdlib=, kinds=, allow=, exclude=, unresolved=)` | Checks imports from selected modules against `forbid` or `only`, resolving relative imports and strict-parent `from` forms. |
| `layers(tree, *, rule, groups, may_import, kinds=, allow=, unresolved=)` | Checks that every module belongs to one group, the layer graph is acyclic, and edges obey `may_import`. |
| `Matcher(find, descend=False)` | Site predicate; `find(node, scope)` returns one label, an iterable of labels, or `None`. |
| `call_to(*names)`, `literal(regex, *, label)`, `ref_to(*names)`, `COMPUTED_IMPORT` | Built-in matchers for calls (and renames), non-docstring literals/f-strings, references, and dynamic imports. |
| `literal_text(node)` | Static text of a string constant or joined f-string segments, for custom matchers. |
| `Exempt(why, count=1, ref=None)`, `Door(count=1)`, `Allow(pin=0, entries={})` | Shrink-only ledger types. `Allow.check(found, *, rule, fix, doors=, where=)` checks any counted population. |
| `Report`, `Finding` | Rule output exposing `findings`, `found`, `examined`, `keys(kind)`, `render()`, and `check()`. |

## Design and diagnostics

See [DESIGN.md](https://github.com/kgruel/archpin/blob/main/DESIGN.md) for the full specification:

- **Ledger semantics:** exact counts, `Allow.pin` enforcement, and `Door` vs. `Exempt` separation.
- **Single-walk AST traversal:** explicit-stack traversal over `ast.iter_child_nodes` with qualname scoping.
- **Import model:** the four import kinds (`eager`, `lazy`, `typing`, `dynamic`), relative resolution, and `forbid`/`only` prefix matching.
- **Loud diagnostics:** `UNPARSABLE` and `UNRESOLVABLE` findings, `COMPUTED_IMPORT` auditing, rename detection, and the ordered finding reference.

## Documentation

- [docs/guide.md](https://github.com/kgruel/archpin/blob/main/docs/guide.md): adopting `archpin` step by step, with guarantees, pitfalls, integration seams and non-fits. The test suite runs its samples.
- [docs/api.md](https://github.com/kgruel/archpin/blob/main/docs/api.md): every public name with signature, semantics and errors. A test holds it to `archpin.__all__`.
- [ROADMAP.md](https://github.com/kgruel/archpin/blob/main/ROADMAP.md): verified defects, consumer needs, deferred items with their triggers, and non-goals.

## License

MIT. See [LICENSE](https://github.com/kgruel/archpin/blob/main/LICENSE).
