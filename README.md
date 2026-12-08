# ratchets

Architecture ratchets for a Python package, written as ordinary tests.

A rule claims where something lives: "every site that opens the database read-only is here", "the
cli never imports storage", "every module belongs to a layer". ratchets parses the package once,
finds every site the rule names, and holds that population exactly against what the test declares.
It never imports or runs the code it reads.

**"ratchets" is a working name, not a settled one.** It appears only in the package name and the
import path. It is not part of any key or finding, so renaming it would not change any consumer's
allowlist.

Version 0.1.0. It is not published. It needs Python 3.12 or newer and has no runtime dependencies.

## Example

```python
from pathlib import Path

from ratchets import Allow, Door, Exempt, Tree, call_to, imports, layers, literal, sites

ROOT = Path(__file__).resolve().parents[1]
TREE = Tree.load(ROOT / "src" / "app", repo=ROOT)


def test_one_decoder():
    sites(TREE, call_to("frombuffer"), rule="one vector decoder",
          doors={"app.storage.vectors::load[frombuffer]": Door()},
          fix="read vectors through app.storage.vectors.load").check()


def test_cli_does_not_import_storage():
    imports(TREE, rule="cli is thin", within=["app.cli.*"], forbid=["app.storage"],
            fix="call app.api").check()


def test_layers():
    layers(TREE, rule="layers",
           groups={"cli": ["app.cli.*"], "api": ["app", "app.api.*"], "storage": ["app.storage.*"]},
           may_import={"cli": ["api"], "api": ["storage"], "storage": []}).check()


ORDER_BY_TIME = Allow(pin=2, entries={
    "app.api.export::export[order-by-time]": Exempt("Newest first across conversations.", count=2),
})


def test_event_order():
    sites(TREE, literal(r"ORDER BY timestamp", label="order-by-time"), rule="event order",
          allow=ORDER_BY_TIME, fix="order events with app.storage.sql.event_order").check()
```

`Report.check()` raises `AssertionError` with every finding rendered. The tests need nothing from
pytest and run under any runner.

## Public API

| Name | What it is |
|---|---|
| `Tree.load(*packages, repo=)` | Parses every `.py` file under each package directory, decoded as Python decodes it (a PEP 263 coding cookie, else UTF-8). Paths are kept relative to `repo`. |
| `Tree.from_sources({path: text})` | A tree from source text. Keys are POSIX paths relative to the import root: `pkg/__init__.py` is `pkg`, and `pkg/mod.py` is `pkg.mod`. |
| `Tree.modules`, `Tree.lines(code=False)`, `Tree.edges(kinds)`, `Tree.hits(match, within=, exclude=)` | The parsed modules, the line count of each path, the import edges, and the matcher hits. `lines()` counts physical lines. `lines(code=True)` counts only lines that hold code: blank and comment-only lines are left out, and docstrings count. |
| `Edge`, `Hit`, `Scope`, `Kind`, `RUNTIME`, `ALL` | Edge and hit records, and the scope a matcher sees. The import kinds are `eager`, `lazy`, `typing` and `dynamic`; `RUNTIME` is every kind except `typing`. |
| `sites(tree, match, *, rule, fix, allow=, doors=, per=, within=, exclude=)` | Counts every site that `match` labels and holds the counts against `doors` and `allow`. |
| `imports(tree, *, rule, within, fix, forbid=, only=, stdlib=, kinds=, allow=, exclude=, unresolved=)` | Finds imports by the selected modules that `forbid` names, or that `only` does not. |
| `layers(tree, *, rule, groups, may_import, kinds=, allow=, unresolved=)` | Every module belongs to one group, and a group imports only itself and what `may_import` lists. |
| `Matcher(find, descend=False)` | A site predicate. `find(node, scope)` returns one label, several labels, or None. |
| `call_to(*names)`, `literal(regex, *, label)`, `ref_to(*names)`, `COMPUTED_IMPORT` | The built-in matchers. |
| `literal_text(node)` | The static text of a string or f-string node, for custom matchers. |
| `Exempt(why, count=1, ref=None)`, `Door(count=1)`, `Allow(pin=0, entries={})` | The ledger. `Allow.check(found, *, rule, fix, doors=, where=)` holds any population against it, not only code sites. |
| `Report`, `Finding` | A rule's result, with `findings`, `found`, `examined`, `keys(kind)`, `render()` and `check()`. |

## The ledger

- **`Exempt`** is debt. It says why one site may break the rule and how many times it may occur
  there. Exemptions live in an `Allow`.
- **`Allow.pin`** must equal the sum of every `Exempt.count` in it. Adding or growing an exemption
  therefore takes two edits. The second edit changes a number, which a reviewer sees in the diff.
- **`Door`** is a permanent owner: the one place the rule's subject is meant to live. Doors are
  passed separately as `doors=`, never inside an `Allow`, and they do not count toward the pin.
- **Every count is exact.**
  - A site that grows fails.
  - A site that shrinks fails until its count is lowered.
  - An entry whose site is gone fails until the entry is deleted.

## Local invariants

These hold for every rule, and the tests in `tests/` check them.

- **Nothing is imported or run.** Reading a package means `ast.parse` and nothing else.
- **There is one walk.** Every rule sees the same tree through the same traversal.
  - The traversal is built on `ast.iter_child_nodes`, so it cannot skip a grammar field by omission.
  - It keeps its own stack, so source nested deeper than Python's recursion limit is still walked.
  - A test derives every statement list in the `ast` grammar and plants an import and a call in each one.
- **A scope is a qualname.**
  - A node belongs to the innermost enclosing def or class (`Cls.meth`, `outer.inner`), or to `<module>`.
  - A def's decorators and default values belong to that def.
- **There are four import kinds.**
  - `eager`: module level and class bodies.
  - `lazy`: inside a def.
  - `typing`: the body of `if TYPE_CHECKING:`, defs in it included. Its `else` branch keeps the outer kind.
    A dynamic import there is `typing` too, because it never runs.
  - `dynamic`: `import_module("a.b")` or `__import__("a.b")` with a literal absolute name.
    `__import__("a", fromlist=["b"])` with a literal `fromlist` is read as `from a import b`.
- **Relative imports are resolved.**
  - `from pkg import sub` reaches `pkg.sub` when that is a module in the tree.
  - A relative import that reaches past the top of its package is an `UNRESOLVABLE` finding.
- **Module patterns have two forms.** `a.b` is exactly that module, and `a.b.*` is that module and everything below it.
  - In `layers()`, an exact pattern beats a subtree, and a deeper subtree beats a shallower one.
  - Two equally specific patterns for one module are a declaration error.
  - A pattern that matches no module is a declaration error, and so is an `exclude=` that leaves nothing to check.
- **A `forbid` or `only` entry covers itself and every name below it.**
  - For example, when an entry is `urllib.parse`, `from urllib import parse` is checked as `urllib.parse`.
  - That tells it apart from `from urllib import request`.
  - `from urllib import *` is forbidden when `urllib.request` is, because ratchets does not read `__all__`.
- **Labels are always part of keys**, `per="module"` keys included, so two labels never merge.
- **ratchets is loud about what it cannot see.**
  - A source that does not decode or parse is an `UNPARSABLE` finding on every rule, and no allowlist can hold it.
  - A computed import is a site that no edge can describe. Computed imports are:
    - `import_module(name)` or `__import__(name)` with a non-literal name;
    - a relative `import_module`;
    - `__import__` with a `level`, a non-literal `fromlist`, or `*`/`**` arguments;
    - any `spec_from_file_location`;
    - a rename of any of those three.
  - `layers()` requires every computed import to be declared in `unresolved=`. `imports()` requires the same when `only=` is given.
    A computed import under `if TYPE_CHECKING:` counts only when the rule's `kinds` include `typing`.
- **A rename is a site**, because calls made through the new name cannot be seen.
  - `from importlib import import_module as im` is a `COMPUTED_IMPORT` site.
  - `from numpy import frombuffer as fb` is a `call_to("frombuffer")` site.
  - An identity rename (`f as f`) is not a site.
- **Counts are exact.** Every count is held exactly, and the pin is the sum of the counts.
- **Order does not matter.** Findings and `render()` do not depend on the order the sources are given in.
- **Every finding says where the problem is and how to fix it.**

## On-disk formats

There are none. ratchets writes no lock, baseline or config file, and it reads only Python source.

The one contract is the **key grammar**. Consumers write these keys in their allowlists and doors:

| Rule | Key | Example |
|---|---|---|
| `sites()` | `module::qualname[label]` | `app.storage.vectors::Cache.load[frombuffer]` |
| `sites(per="module")` | `module[label]` | `app.cli.main[frozen]` |
| `imports()` | `module -> imported` | `app.cli.query -> app.storage` |
| `layers()` | `module -> target module` | `app.cli.query -> app.storage.sqlite` |
| computed imports | `module::qualname[function]` | `app.serve::require[__import__]` |

Changing how a key is derived is a breaking change. The rendered text of a report is not a contract.

## Findings

A report lists its findings in this order:

| Kind | Meaning |
|---|---|
| `UNPARSABLE` | A source does not parse. No allowlist can hold it. |
| `UNRESOLVABLE` | A relative import reaches past the top of its package. |
| `DECLARATION` | The rule itself is wrong. For example, a pattern matches nothing, two groups tie, or an entry has the wrong type. |
| `UNGROUPED` | A module of the tree, or a module the tree imports, belongs to no layer. |
| `CYCLE` | The allowed layer graph has a cycle. |
| `NEW` | A site that no declaration covers. |
| `COUNT_UP` / `COUNT_DOWN` | A declared site occurs more times, or fewer times, than declared. |
| `VANISHED` | An exemption's site is gone. |
| `MISSING_DOOR` | A door's owner was not found, so the rule checks nothing. |
| `PIN` | The pin is not the sum of the counts. |
| `BLANK_WHY` | An exemption gives no reason. |

## Not in v0.1

- A semantic-mutant runner.
- A lock or baseline, an accept flag, or a diff against a git base.
- Alias and binding resolution, and call graphs. Matching by name over-approximates instead, and does so loudly.
- Rules that only one repo has.
- A frozen-dataclass matcher. The painted example writes its own in about ten lines.
- A module-cycle rule. It is three lines of `graphlib` in the consumer.
- `surface()`, a per-file line cap, and a total-line budget. `Tree.lines()` is enough for a consumer to write its own ceiling in three lines.
- Non-Python scans, runtime `__all__` resolution, a CLI, DOT output, a pytest plugin, TOML, and lexicon or SPEC parity.

## The Python floor

ratchets needs Python 3.12. painted and stream-archiver declare 3.11, so they can adopt it only if
their tests run on 3.12 or newer.

## Examples

`examples/painted/painted_architecture.py` ports painted's architecture tests to ratchets without
touching painted. `tests/test_example_painted.py` runs the port on a small copy of painted's layout.

With `PAINTED_REPO` set to a painted checkout, the test also checks two things:
- the port and painted's own tests agree on the real tree;
- each planted violation fails both.

## Development

```bash
./dev setup     # uv sync on Python 3.12
./dev lint      # ty, ruff check, ruff format --check
./dev test      # the default suite
./dev check     # lint + test
./dev parity    # the siftd parity lane (needs SIFTD_SRC and FROZEN)
```

The default suite needs neither siftd nor painted.

`tests/parity/` ports part of siftd's `tests/architecture/` and checks every port against the original over `SIFTD_SRC`:
- each port must find the same population as the original;
- each port must give the same verdict on planted violations;
- each approved difference is stated in the test that allows it.

The lane is skipped unless `SIFTD_SRC` and `FROZEN` are both set. It never imports siftd. It loads
siftd's stdlib-only `tests/architecture` helpers from `SIFTD_SRC`, and it plants violations only in
temporary copies.

## Origin

Parts of ratchets come from siftd at commit `692be278`.

| ratchets | siftd | How |
|---|---|---|
| `_tree.literal_text` | `tests/architecture/support.py` `literal_text` | The body is copied unchanged. The docstring is shortened to drop references to siftd's tests, and ruff reflowed one expression at 120 columns. |
| `_tree.docstring_ids` | `tests/architecture/support.py` `docstring_ids` | The body is copied unchanged. The docstring is shortened. (siftd's `@cache` sits on `parsed_sources`, which has no counterpart: a `Tree` parses each file once.) |
| `_tree._traverse` | `tests/architecture/support.py` `sites_by_function` | Rewritten. Scopes are qualnames instead of bare function names, descent is explicit, and the walk keeps its own stack. |
| `_tree.Tree._module_edges` | `tests/architecture/import_graph.py` `imported_modules` | Rewritten. It adds import kinds, `TYPE_CHECKING`, literal dynamic imports (with `__import__`'s `fromlist`), and `from pkg import sub` resolution. |

## Licence

MIT. See `LICENSE`.
