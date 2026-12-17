# archpin design

Why `archpin` behaves as it does: invariants, edge cases and limits. For install and an example, see [README.md](README.md). For tasks, see [docs/guide.md](docs/guide.md). For signatures, see [docs/api.md](docs/api.md).

## The ledger

- **`Exempt`** is debt. It says why one site may break the rule and how many times. Exemptions live in an `Allow`.
- **`Allow.pin`** must equal the sum of every `Exempt.count` in it. Adding or growing an exemption takes two edits, and the second changes a number a reviewer sees in the diff.
- **`Door`** is a permanent owner: the one place the rule's subject is meant to live. It says why that place is the owner, as an `Exempt` says why a site is debt. Doors are passed as `doors=`, never inside an `Allow`, and do not count toward the pin.
- **Every count is exact.** A site that grows fails. A site that shrinks fails until its count is lowered. An entry whose site is gone fails until the entry is deleted.
- **`archpin` claims locations, not verdicts.** A rule says "these 11 sites", never "this is safe at run time". Keep the test that holds the verdict next to the rule.
- **Fix text computes its pin target from the declared pin alone.** The pin edits of two findings therefore do not compose. Make the entry edits, then take the pin from the next run's `PIN` finding.
- **`BLANK_WHY` fires only on an empty or whitespace `why`, on an `Exempt` or a `Door`.** A placeholder such as `"TODO"` passes. A printer that emits placeholders would become an accept flag, so print `Exempt("")`.

## Invariants

The tests in `tests/` check these for every rule.

- **Nothing is imported or run.** Reading a package means `ast.parse` and nothing else. It uses the grammar of the interpreter running the tests.
- **There is one walk.** Every rule sees the same tree through the same traversal.
  - It is built on `ast.iter_child_nodes`, so it cannot skip a grammar field by omission.
  - It keeps its own stack, so source nested deeper than the recursion limit is still walked.
  - A test derives every statement list in the `ast` grammar and plants an import and a call in each.
- **A scope is a qualname.** A node belongs to the innermost enclosing def or class (`Cls.meth`, `outer.inner`), or to `<module>`. A def's decorators and defaults belong to that def.
- **There are four import kinds.**
  - `eager`: module level, and class bodies outside any def.
  - `lazy`: inside a def, class bodies in it included.
  - `typing`: the body of `if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`, defs in it included. Its `else` branch keeps the outer kind. A dynamic import there is `typing` too, because it never runs.
  - `dynamic`: `import_module("a.b")` or `__import__("a.b")` with a literal absolute name. `__import__("a", fromlist=["b"])` with a literal `fromlist` is read as `from a import b`.
- **Relative imports are resolved.** `from pkg import sub` reaches `pkg.sub` when that is a module in the tree. A relative import past the top of its package is `UNRESOLVABLE`.
- **Module patterns have two forms.** `a.b` is exactly that module. `a.b.*` is that module and everything below it.
  - In `layers()`, an exact pattern beats a subtree, and a deeper subtree beats a shallower one. Two equally specific patterns for one module are a `DECLARATION`.
  - A `within`, `exclude` or group pattern that matches no module is a `DECLARATION`, and so is a selection that leaves nothing to check.
- **A `forbid` or `only` entry covers itself and every name below it.** With the entry `urllib.parse`, `from urllib import parse` is checked as `urllib.parse`, which tells it apart from `from urllib import request`. `from urllib import *` is forbidden when `urllib.request` is, because `archpin` does not read `__all__`.
- **A `forbid` or `only` entry that matches no module is not reported.** After the forbidden module is renamed, the rule checks nothing. Assert the name in the test: `assert "app.http_retry" in TREE.modules`.
- **Labels are part of every key**, `per="module"` keys included, so two labels never merge.
- **A rename is a site**, because calls made through the new name cannot be seen. `from importlib import import_module as im` is a `COMPUTED_IMPORT` site. `from numpy import frombuffer as fb` is a `call_to("frombuffer")` site. An identity rename (`f as f`) is not a site.
- **Name matching over-approximates on purpose.** `call_to("connect")` matches `.connect()` on any receiver. Check the receiver in your own matcher.
- **`literal()` skips only docstrings.** A substring pattern also counts print and help text. Anchor the pattern (`^twitter$`) or exempt the site.
- **Order does not matter.** Findings, keys and `render()` do not depend on the order of the sources.
- **Every finding says where the problem is and how to fix it.** A fix names a location, not a cause. `MISSING_DOOR` says "no site matches this door", not "the owner moved".
- **Keys are scope-granular by default.** Moving a literal to another function is `VANISHED` plus `NEW`. Use `per="module"` if that churn costs more than the exact location is worth.

## Diagnostics and computed imports

`archpin` is loud about what it cannot see.

- **`UNPARSABLE`:** a source that does not decode or parse (syntax error, invalid encoding, newer syntax than the interpreter knows, AST recursion overflow). Every rule reports it. No allowlist can hold it.
- **`UNRESOLVABLE`:** a relative import past the top of its package. Every rule reports it. No allowlist can hold it.
- **`COMPUTED_IMPORT`:** a site that no static import edge can describe.
  - `import_module(name)` or `__import__(name)` with a non-literal name.
  - A relative `import_module`.
  - `__import__` with a `level`, a non-literal `fromlist`, or `*` or `**` arguments.
  - Any `spec_from_file_location`.
  - A rename of any of those three.
- `layers()` requires every computed import to be declared in `allow_computed=`. `imports()` requires the same when `only=` is given or `allow_computed=` is passed. `forbid=` alone ignores computed imports. A computed import under `if TYPE_CHECKING:` counts only when the rule's `kinds` include `typing`. `kinds` filters no other computed import.
- `Allow.check` reports neither `UNPARSABLE` nor `UNRESOLVABLE`. A population computed from a `Tree` is blind to unparsable modules, so run at least one built-in rule on the same tree.

## On-disk formats and key grammar

`archpin` writes no lock, baseline, cache or config file, and it reads only Python source.

The one contract is the key grammar. Consumers write these keys in their allowlists and doors:

| Rule | Key | Example |
|---|---|---|
| `sites()` | `module::qualname[label]` | `app.storage.vectors::Cache.load[frombuffer]` |
| `sites(per="module")` | `module[label]` | `app.cli.main[frozen]` |
| `imports()` | `module -> imported` | `app.cli.query -> app.storage` |
| `layers()` | `module -> target module` | `app.cli.query -> app.storage.sqlite` |
| computed imports | `module::qualname[function]` | `app.serve::require[__import__]` |

Changing how a key is derived is a breaking change. The rendered text of a report is not a contract. Whether finding kind names are a contract is open ([ROADMAP.md, X2](ROADMAP.md#decisions)).

## Findings

A report lists findings in this order:

| Kind | Meaning |
|---|---|
| `UNPARSABLE` | A source does not decode or parse. No allowlist can hold it. |
| `UNRESOLVABLE` | A relative import reaches past the top of its package. No allowlist can hold it. |
| `DECLARATION` | The rule itself is wrong: a pattern matches nothing, two groups tie, an entry has the wrong type. |
| `UNGROUPED` | A module of the tree, or a module the tree imports, belongs to no layer. |
| `CYCLE` | The allowed layer graph has a cycle. |
| `NEW` | A site that no declaration covers. |
| `COUNT_UP` / `COUNT_DOWN` | A declared site occurs more times, or fewer times, than declared. |
| `VANISHED` | An exemption's site is gone. |
| `MISSING_DOOR` | No site matches a declared door. |
| `PIN` | The pin is not the sum of the counts. |
| `BLANK_WHY` | An exemption or a door gives no reason. |

## Limits and where the work goes instead

| Need | Why not `archpin` | Where it lives |
|---|---|---|
| Run-time verdicts: transitive loading, "no network under a lock", rebuild determinism | A static rule cannot see them | A subprocess or behaviour test. Pin its located half, such as `kinds=frozenset({"eager"})` |
| Scanning `.md`, `.toml` or `.sh` files | Python source only | Your own grep, held by `Allow.check` |
| Alias and binding resolution, call graphs | Name matching over-approximates, loudly | A matcher that checks receivers |
| Imports that resolve through extra `sys.path` roots, such as `from _common import x` in a flat `scripts/` folder | An absolute import is read as written, so `_common` looks like an external module | Package the code |
| Thread safety | Untested, so not promised. No method mutates a built tree, and a tree holds no lock | Share a tree across threads at your own risk |
| Deciding which invariants are real, and writing each `why` | A judgment | The owner |
| Dataflow between values | Not a location claim | A declared registry plus a property test |
| Parameter parity across CLI, REST and MCP surfaces | The duplication is the bug | One declaration that generates all surfaces |

## Not in v0.1

- A semantic-mutant runner.
- A lock or baseline, an accept flag, or a diff against a git base.
- Rules that only one repo has, such as a reader of test-suite shape or review lanes ([ROADMAP.md, L4](ROADMAP.md#deferred-with-the-trigger-that-revives-each)).
- A frozen-dataclass matcher. The example suite in `examples/` writes its own in about ten lines.
- A module-cycle rule. It is three lines of `graphlib.TopologicalSorter` over `tree.edges()`.
- A line-count cap. `Tree.lines(code=True)` lets a consumer write one in three lines.
- Runtime `__all__` resolution, a CLI, DOT output, a pytest plugin, and TOML configuration.

## Cost

Import edges are computed once, when the tree is built, so `imports(forbid=)` is nearly free. `sites()` walks its selection on every call. `layers()`, and `imports()` given `only=` or `allow_computed=`, walk again for computed imports. Nothing is cached between calls.

| Tree | Build | Per `sites()` call |
|---|---|---|
| 101 modules, 21,927 code lines | 0.44-0.56 s | 0.21-0.22 s |
| 40 modules, 11,673 code lines | 0.25-0.71 s | 0.12-0.16 s |

Both rows are consumer trees. The 40-module row was measured on Python 3.12 in December 2026. Under pytest-xdist every worker imports every test module, so a module-level `TREE` is built once per worker. Rules called inside test functions run once in total. Rules called at module level run once per worker. No consumer has set a budget. A one-pass scan is deferred ([ROADMAP.md, L1](ROADMAP.md#deferred-with-the-trigger-that-revives-each)).

## Python floor

`archpin` requires Python 3.12 or newer. Older packages can still be checked from a 3.12+ test environment, because `archpin` parses source text and never imports the target. Two limits apply.

- **Declaring it.** If `requires-python` admits 3.11, a plain `archpin` dev dependency fails uv's universal resolution. Raise the project floor, or declare `archpin; python_version >= '3.12'`. On 3.11 the architecture tests then fail at import unless they skip themselves, for example with `pytest.importorskip("archpin")`.
- **Parsing it.** `ast.parse` uses the grammar of the running interpreter, so 3.13 syntax is `UNPARSABLE` under 3.12. Run the gate on a Python at least as new as the newest syntax in the package.

## Examples and development

`examples/` holds a complete architecture test suite on `archpin`. `./dev test` runs each of its rules on a miniature layout and checks that each planted violation fails only its owning rule.

```bash
./dev setup     # uv sync on Python 3.12
./dev lint      # ty, ruff check, ruff format --check
./dev test      # the default suite
./dev check     # lint + test
```
