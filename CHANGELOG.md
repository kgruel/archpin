# Changelog

## [Unreleased]

## [0.1.0] - unreleased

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
- An example port of painted's architecture tests, and an opt-in parity lane against siftd's `tests/architecture`.
