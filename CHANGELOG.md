# Changelog

## [Unreleased]

## [0.2.0] - 2026-12-21

### Added

- `docs/guide.md`: adopting `archpin`, with runnable samples.
- `docs/api.md`: reference for every public name.
- `ROADMAP.md`.
- `tests/test_docs.py`: runs the `python runnable` fences of README.md and docs/guide.md in order, and caps `python not-runnable: <reason>` fences at `NOT_RUNNABLE_CEILING`. It holds `docs/api.md` to `__all__` and to each public method and property. It fails when Markdown names a home or scratchpad path or cites code by line number, when a cited DESIGN.md heading does not exist, when a CHANGELOG.md heading is malformed or dated unlike its tag, and when a README.md link to a repository file is not pinned to `v<project.version>`.
- `tests/test_docs_archpin.py`: fails when `archpin` gains a public submodule.

### Changed

- **Breaking:** `imports()` and `layers()` take the computed-import allowlist as `allow_computed=`, not `unresolved=`, and its findings name the `computed-import allowlist`. The old name read like the `UNRESOLVABLE` finding, which is a different case. Migrate: rename `unresolved=` to `allow_computed=`.
- **Breaking:** `Door` takes a required `why` and an optional `ref`, as `Exempt` does: `Door(why, count=1, ref=None)`. A blank `why` is `BLANK_WHY`, a non-`str` `why` is a `DECLARATION`, and `MISSING_DOOR` repeats the `why`. A door's `COUNT_UP` and `COUNT_DOWN` fix says `set count a -> b`. Migrate: write `Door("why this site is the owner")` for `Door()`, and `Door("why", count=n)` for `Door(count=n)`.
- `publish.yml` fails unless the ref is the tag `refs/tags/v` plus `project.version`, so a tag pushed without a version bump, or a manual dispatch from a branch (even one named like the tag), no longer ends green with nothing uploaded. The guard is its own job, and both CI and the publish job need it, so a wrong ref tests, builds and uploads nothing. `tests/test_workflows.py` runs the guard's script against drawn tag and branch names.
- CI runs `./dev check`, and nothing else that checks the code, under each Python in the matrix. `run_uv` reads `UV_PYTHON`, which CI sets per cell, and runs 3.12 when it is unset.
- README.md links to other files in the repository pin the tag `v<project.version>`, so the PyPI page links the docs of the installed version.
- `Tree(files)` is a supported entry point: docs/api.md describes it, its docstring no longer steers callers away, and a property holds it equal to `Tree.from_sources` over the same triples. The duplicate-module error names the remedy: load separate trees, or name the modules with `Tree(files)`.

### Fixed

- docs/api.md and docs/guide.md no longer say `kinds` selects which computed imports `layers()` holds: every computed import is held, and `kinds` only admits those under `if TYPE_CHECKING:` (as DESIGN.md says). `tests/test_edges.py` pins it for `layers()` and `imports()`.
- A `bytes` source whose coding cookie names a non-text codec (`# coding: hex`, `base64`, `rot_13`, `zlib`) is an `UNPARSABLE` finding instead of a `LookupError` out of `Tree()`.
- `Tree(files)` reads a path that separates with `\` as `/`-separated when it decides whether a module is a package, so `str(path)` on Windows no longer resolves `from . import x` in an `__init__.py` against the parent package.
- `MISSING_DOOR` fix text makes a location claim: no site matches the door, so point the Door at the owner's new key if it moved, or create the owner if it does not exist. It no longer calls the rule vacuous or assumes a move.
- `NEW` fix text names `count=n` when a new site is found n > 1 times, so following it literally gives a clean ledger instead of `COUNT_UP` and `PIN`.
- `Report.render()` heads the report `archpin '<rule>': ...` instead of the pre-rename `ratchet '<rule>': ...`. Rendered text is not a contract.
- A wrongly typed declaration field is a `DECLARATION` finding instead of an exception: `Exempt.why` that is not a `str`, and `Exempt.count`, `Door.count` or `Allow.pin` that is not an `int` (a `bool` included). An ill-typed count suspends the `PIN` check until it is an `int`.
- An `Allow.entries` or `doors=` that is not a mapping raises a `TypeError` that names it, instead of whatever `dict()` or `.items()` raised. docs/api.md no longer claims a wrongly typed `Allow.entries` is a `DECLARATION`, and its `Allow.check` row lists `pin`.
- README: the sample report's path is relative to `repo=` and its module count matches the Quickstart. The `MISSING_DOOR` bullet no longer claims a rule cannot go silently vacuous.
- DESIGN: the Python floor section states the dependency-marker and parser-grammar limits.
- This file: 0.1.0 carries its tag date.

## [0.1.0] - 2026-12-09

### Added

- `Tree`: parses a package once and never imports it.
  - Gives line counts per path, as physical lines or as code lines (`lines(code=True)`).
  - Classifies import edges as eager, lazy, typing or dynamic.
  - Gives matcher hits scoped by qualname.
  - `Tree.from_sources` takes POSIX path keys.
- Rules:
  - `sites()`: counted populations held against doors and an allowlist.
  - `imports()`: allow-only and forbidden imports, with strict-parent `from` resolution.
  - `layers()`: exact and subtree group patterns, ungrouped modules, and acyclic layers.
- Matchers: `call_to`, `literal`, `ref_to`, `COMPUTED_IMPORT`, plus `Matcher` for custom matchers that can return several labels and choose whether to descend.
- The ledger:
  - `Exempt`: shrink-only debt with a reason and an exact count.
  - `Door`: a permanent owner.
  - `Allow`: a pin equal to the sum of the counts.
  - `Report`: its `check()` raises `AssertionError` with every finding rendered.
- Two kinds of finding no allowlist can hold, reported on every rule:
  - `UNPARSABLE`: a source that does not parse;
  - `UNRESOLVABLE`: a relative import past the top of its package.
- An example architecture suite in `examples/`, and an opt-in parity lane, `./dev parity`, that checks a port onto `archpin` against the hand-written architecture tests it replaces.
