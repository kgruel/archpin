# archpin design

Detailed semantics, invariants, and diagnostics for `archpin`. For installation, a quickstart, and the API summary, see [README.md](README.md).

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
  - `from urllib import *` is forbidden when `urllib.request` is, because `archpin` does not read `__all__`.
- **Labels are always part of keys**, `per="module"` keys included, so two labels never merge.
- **A rename is a site**, because calls made through the new name cannot be seen.
  - `from importlib import import_module as im` is a `COMPUTED_IMPORT` site.
  - `from numpy import frombuffer as fb` is a `call_to("frombuffer")` site.
  - An identity rename (`f as f`) is not a site.
- **Counts are exact.** Every count is held exactly, and the pin is the sum of the counts.
- **Order does not matter.** Findings and `render()` do not depend on the order the sources are given in.
- **Every finding says where the problem is and how to fix it.**

## Diagnostics and computed imports

`archpin` is loud about what it cannot see:

- **Unparsable sources:** A source file that does not decode or parse (including syntax errors, invalid encoding bytes, or AST recursion overflow) produces an `UNPARSABLE` finding on every rule. No allowlist can hold it.
- **Unresolvable relative imports:** A relative import that walks past the top of its package produces an `UNRESOLVABLE` finding on every rule. No allowlist can hold it.
- **Computed imports (`COMPUTED_IMPORT`):** A site that no static import edge can describe:
  - `import_module(name)` or `__import__(name)` with a non-literal name;
  - a relative `import_module`;
  - `__import__` with a `level`, a non-literal `fromlist`, or `*`/`**` arguments;
  - any `spec_from_file_location`;
  - a rename of any of those three (`from importlib import import_module as _im`).
- `layers()` requires every computed import to be declared in `unresolved=`. `imports()` requires the same when `only=` is given (or whenever `unresolved=` is passed explicitly). A computed import under `if TYPE_CHECKING:` counts only when the rule's `kinds` include `typing`.

## On-disk formats and key grammar

There are no on-disk formats. `archpin` writes no lock, baseline, or config file, and it reads only Python source.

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
| `UNPARSABLE` | A source does not decode or parse. No allowlist can hold it. |
| `UNRESOLVABLE` | A relative import reaches past the top of its package. No allowlist can hold it. |
| `DECLARATION` | The rule itself is wrong. For example, a pattern matches nothing, two groups tie, or an entry has the wrong type. |
| `UNGROUPED` | A module of the tree, or a module the tree imports, belongs to no layer. |
| `CYCLE` | The allowed layer graph has a cycle. |
| `NEW` | A site that no declaration covers. |
| `COUNT_UP` / `COUNT_DOWN` | A declared site occurs more times, or fewer times, than declared. |
| `VANISHED` | An exemption's site is gone. |
| `MISSING_DOOR` | No site matches a declared door: its owner moved or does not exist. |
| `PIN` | The pin is not the sum of the counts. |
| `BLANK_WHY` | An exemption gives no reason. |

## Not in v0.1

- A semantic-mutant runner.
- A lock or baseline, an accept flag, or a diff against a git base.
- Alias and binding resolution, and call graphs. Matching by name over-approximates instead, and does so loudly.
- Rules that only one repo has.
- A frozen-dataclass matcher. The example in `examples/painted/painted_architecture.py` writes its own in about ten lines.
- A module-cycle rule. It is three lines of `graphlib.TopologicalSorter` in the consumer.
- A per-file line cap or total-line budget helper. `Tree.lines(code=True)` is enough for a consumer to write its own ceiling in three lines.
- Non-Python scans, runtime `__all__` resolution, a CLI, DOT output, a pytest plugin, and TOML configuration.

## Python floor

`archpin` requires Python 3.12 or newer. Packages targeting older Python versions can still run `archpin` in a 3.12+ test environment because `archpin` parses source text directly and never imports the target package. Two limits apply:

- **Declaring it.** If `requires-python` admits 3.11, a plain `archpin` dev dependency fails uv's universal resolution. Declare `archpin; python_version >= '3.12'`. On 3.11 the architecture tests then fail at import unless they skip themselves.
- **Parsing it.** `ast.parse` uses the grammar of the interpreter running the tests, so newer syntax is `UNPARSABLE`. Run the gate on a Python at least as new as the newest syntax in the package.

## Examples and development

`examples/painted/painted_architecture.py` shows a complete architecture test suite written on `archpin` (layer boundaries, dependency allowlists, custom matchers for frozen dataclasses, private imports, bare raises, and `len()` guardrails). `tests/test_example_painted.py` exercises every rule on a miniature layout and verifies each planted violation fails only its owning rule.

```bash
./dev setup     # uv sync on Python 3.12
./dev lint      # ty, ruff check, ruff format --check
./dev test      # the default suite
./dev check     # lint + test
```
