# archpin roadmap

State at `269622e`, tagged `v0.1.0`. An item whose **Status:** reads "done, unreleased" is fixed on the `wave0` branch
and waits for 0.1.1; its `path:line` citations still describe `269622e`.

Two consumers shape the plan. siftd uses archpin as a dev dependency (eight rules plus test-shape ledgers). A second
application, a multi-platform project of ten pyprojects, has mapped its rules onto archpin but has not adopted it
([docs/guide.md](docs/guide.md#integration-seams-in-the-two-worked-consumers)).

Each item cites the archpin `path:line` it rests on and the failing scenario or consumer need behind it.

## Now: verified defects

Each defect is reproduced. Runnable samples in `docs/guide.md` pinned N1 and N2 (steps 5 and 6) and changed with the
fix. N1 to N4 are done on this branch, unreleased.

### N1. `MISSING_DOOR` fix text names a cause it cannot know

- **Where:** `src/archpin/_ledger.py:188-196`.
- **Scenario:** a door guards "every test package loads the hermetic plugin": `Door()` on
  `tests_web.conftest::<module>[pytest_plugins]`. That conftest does not exist. The fix reads "the owner was not found,
  so the rule is vacuous: point the Door at the current owner". The owner never moved, so the right edit is to create
  it.
- **Change:** narrow the text to a location claim: "no site matches this door: if the owner moved, point the Door at it;
  if it is gone, restore it". Add `Door(fix=...)` only if a consumer still needs it afterwards.
- **Sweep:** the step 5 sample and the pitfall row in `docs/guide.md`.
- **Consumers:** any door whose owner must exist rather than move. The second application's probe hit it. That rule may
  give way to a `pytest11` entry point, which needs no door.
- **Status:** done, unreleased. The text is narrowed; `Door(fix=)` is not added. Pinned by
  `test_missing_door_fix_names_a_location_not_a_cause` and the step 5 sample.

### N2. `NEW` fix text omits the count when a new site occurs more than once

- **Where:** `src/archpin/_ledger.py:232-239`.
- **Scenario:** `def f(): go(); go(); go()` under `Allow()` gives "declare Exempt(why=...) and raise pin 0 -> 3".
  Following that literally, with `Exempt("legacy helper")` and `pin=3`, gives two findings:
  - `COUNT_UP`, "raise count 1 -> 3 and pin 3 -> 5". The pin target is computed from the inconsistent pin.
  - `PIN`, "set pin=1".
- **Change:** when n > 1, say `declare Exempt(why=..., count=n)`.
- **Ratchet:** in `tests/test_properties.py:736`, assert that every `NEW` fix for a key found n > 1 times names
  `count=n`.
- **Sweep:** the step 6 sample in `docs/guide.md`.
- **Consumers:** the second application, which declares about 130 keys to bootstrap its ledgers, and siftd for any new
  site that occurs more than once.
- **Status:** done, unreleased. The ratchet is broader than planned:
  `test_following_a_ledger_fix_literally_clears_it` makes the edits every `NEW`, `COUNT_UP`, `COUNT_DOWN` and
  `VANISHED` fix names, from a clean ledger, and asserts the result is clean.

### N3. `Report.render()` says `ratchet`

- **Where:** `src/archpin/_ledger.py:93`, vocabulary from before the rename in `3f846dc`.
- **Scenario:** every failing check prints `ratchet 'event order': 1 finding (examined 7)`.
- **Change:** drop the word, or print `archpin`. Rendered text is not a contract (DESIGN.md:85), so no deprecation is
  needed.
- **Sweep:** the `README.md` sample output, `tests/test_edges.py:270` and the `Report.render` entry in `docs/api.md`.
  Keep the `": clean"` suffix that `tests/test_example_painted.py:132` counts.
- **Consumers:** siftd prints `render()` but pins none of its text (a grep of its tests and scripts).
- **Status:** done, unreleased. The header prints `archpin`. `test_dogfood_no_message_uses_the_pre_rename_name` holds
  every literal in `src/archpin` to an empty allowlist for the old name.

### N4. A wrongly typed `Exempt` field raises instead of reporting

- **Where:** `src/archpin/_ledger.py:143`, `:146`.
- **Scenario:** `Allow(pin=1, entries={"k": Exempt(None)}).check({"k": 1}, rule="r", fix="f")` raises `AttributeError:
  'NoneType' object has no attribute 'strip'`. `Exempt("x", count="2")` raises `TypeError`. A non-`Exempt` entry and a
  count below 1 are `DECLARATION` findings (`_ledger.py:134-145`).
- **Change:** report `DECLARATION` for a non-`str` `why` or a non-`int` `count`, as for a non-`Exempt` entry.
- **Severity:** low. `ty` flags both statically.
- **Sweep:** the `Exempt` entry and the rules preamble in `docs/api.md`.
- **Status:** done, unreleased. Widened to every declaration field that `ledger()` does arithmetic on: `Door.count` and
  `Allow.pin` crashed the same way. A `bool` count or pin is a `DECLARATION` too. Pinned by
  `test_a_malformed_declaration_is_a_finding_not_an_exception`.

## Next: what a named consumer needs

Most consumer asks dissolved into compositions of the current API, written up in `docs/guide.md` (steps 6-8 and
Testing). Two archpin changes remain, and consumer-side gates decide when either matters.

**Consumer-side gates (not archpin changes):**

| Gate | Consumer | Evidence | Unblocks |
|---|---|---|---|
| `requires-python >= 3.12` in all ten pyprojects | second application | Its pyprojects admit 3.11, so uv's universal resolution finds no solution for archpin (guide, step 1) | Installing archpin |
| Platforms packaged as `<app>_<platform>` | second application | Same-named `scripts/` directories collide in `Tree.load`, and imports between them resolve as external (guide, Integration seams) | `Tree.load` over platform code; `layers()` and `imports(only=)` across platforms |
| A published archpin, not an editable path to a local checkout | siftd | The dependency resolves only where that checkout exists | CI on a machine without the checkout |

**Sequence:**

1. N1 and N2 are one change to the fix text of `ledger()`. N3 follows. N4 is independent. Land N1 to N3 before the
   second application bootstraps its ledgers, which waits on the Python floor gate.
2. X1 can land any time. It matters once that gate opens. Done on this branch.
3. X2 is a decision that blocks no archpin change. It must precede any rename of a finding kind. N3 renames none.

### X1. Make `Tree(files)` the supported entry point for same-named directories

- **Consumer:** the second application. Its nine `tests/` packages collide in `Tree.load` even after packaging, and its
  flat `scripts/` directories collide until the platforms are packaged. Its probe already builds its tree through the
  constructor.
- **Gated by:** the Python floor. X1 matters only for trees that span same-named directories.
- **API sketch:** no new API.
  - Add a `Tree(files)` row to the README's Public API table.
  - Stop the constructor's docstring (`_tree.py:223-224`) steering callers away.
  - Make the duplicate-name error (`_tree.py:229`) name the remedy: `module 'tests.conftest' comes from both
    a/tests/conftest.py and b/tests/conftest.py: load them as separate trees, or name the modules with Tree(files)`.
  - Add a property that `Tree(files)` over the same triples equals `from_sources`, as `tests/test_properties.py:419`
    does for `load`.
- **Size:** S.
- **Status:** done, unreleased. README row, constructor docstring, the duplicate-name error, a guide sample, and
  `test_tree_from_files_matches_from_sources` (over text and bytes sources).

### X2. Decide whether finding kind names are part of the contract

- **Consumer:** siftd keys its review lanes on `"VANISHED"`, `"COUNT_DOWN"`, `"NEW"` and `"COUNT_UP"`, and one of its
  tests matches `NEW` in its pending-item text. DESIGN.md:75 calls the key grammar "the one contract". Kind names are
  not in it.
- **Risk:** renaming `VANISHED` would move paid debt into siftd's blocking lane in every run.
- **API sketch:**
  - State in DESIGN, "On-disk formats and key grammar", that `Finding.kind` values are contract.
  - Pin `KINDS` (`_ledger.py:9-22`) against DESIGN's Findings table in a test.
- **Size:** S.
- **Status:** undecided.

## Later: deferred, each with the trigger that revives it

| Item | Asked by | Today | Revive when | Constraint when it lands |
|---|---|---|---|---|
| One-pass scan: `Tree.scan(matchers: Mapping[str, Matcher]) -> Mapping[str, list[Hit]]`, plus `sites(..., hits=)` | The second application, for suite cost | Each `sites()` call walks again: 0.21 s there, 0.12-0.16 s on siftd (guide, Cost) | A consumer that builds one tree per process and calls rules inside test functions measures above a budget its owner has set. No budget is set | Keys and per-matcher descent unchanged |
| Public `Tree.problems(rule) -> list[Finding]` and `Tree.select(within, exclude, *, rule) -> tuple[frozenset[str], list[Finding]]` | The second application, for custom populations that stay loud. Review narrowed the gap to these two methods | One built-in rule per tree keeps a suite loud, because every built-in rule reports `UNPARSABLE` (`_rules.py:15-16`; guide, step 8) | A consumer whose rules over a tree are all `Allow.check` compositions, or the one-pass scan, which needs both | `_rules.py` is rewritten on them, which removes its reach into `_problems` and `_select` (`_rules.py:16`, `:42`). `_hits(typing=)` (`:73`) and `_module_path` (`:262`) stay private |
| Function-scoped selection | The second application, for rules confined to one function | A qualname check in a matcher plus a `Door` anchor (guide, step 7) | Another consumer needs it. The second application's other use for it dissolved on review | Must report `DECLARATION` when no scope matches, which a matcher combinator cannot. Must not touch the key grammar (DESIGN.md:75-85) |
| Review lanes on `Report` | siftd. Review kept its lane split as the defensible part of a broader helper proposal and refuted a proposal with the lanes inverted | siftd's lane code, 61 lines | A second consumer adopts an owner-edit gate | siftd's semantics: `VANISHED` and `COUNT_DOWN` pending, every other kind blocking. Env-var policy stays with the consumer |
| Teeth helper | The second application, for planted-violation tests | The four-line base-relative recipe (guide, Testing) | Two consumers' copies diverge, for example one asserts a clean base while carrying `Exempt` debt | Assert what the plant adds, never a clean base |
| Port hand-rolled ratchets from related libraries | Related libraries that hold invariants in hand-written tests | 970 lines of invariant tests across six libraries, none on archpin. Not all are AST ratchets: one library's include run-time parity across its surfaces | Before the `Tree.problems` or function-scoped selection items are designed. A port is the second consumer they wait for | None |

## Non-goals

Requests refused or narrowed on review while mapping the two consumers are listed in the guide's [Not
here](docs/guide.md#not-here-and-where-it-lives-instead) table. Two more:

- **`Report.as_allow()`, or treating `"TODO"` as blank.** `Exempt("TODO")` passes, so a printer becomes an accept flag
  (DESIGN.md:108). Detecting placeholders would widen a check whose claim is "no reason given". A consumer printer that
  emits `Exempt("")` covers the need (guide, step 6).
- **Flat-layout loading in `Tree.load`.** It bakes a legacy layout into the library. Package the platforms, and use X1
  until then.

## Release hygiene

- **CHANGELOG.** `[0.1.0]` read "unreleased" although the annotated tag `v0.1.0` (2026-12-09) exists. It now reads
  `[0.1.0] - 2026-12-09` under an `[Unreleased]` heading. Whether related libraries share one heading convention is
  undecided.
- **CI vs `./dev check`.** They differ:

  | Step | `./dev check` | `.github/workflows/ci.yml` |
  |---|---|---|
  | ty | `src/ tests/ examples/` (`scripts/lint.sh:10`) | whole project |
  | ruff check | `src/ tests/ examples/` | `.` |
  | ruff format --check | yes (`scripts/lint.sh:16`) | yes, on this branch |
  | pytest | `tests/` | `testpaths = ["tests"]` |
  | Python | 3.12 only: `run_uv` hard-codes `--python 3.12` (`scripts/lib/dev.sh:36`) | 3.12, 3.13, 3.14 |
  | Parity lane | opt-in, `./dev parity` | not run |

  The simplest parity is for CI to run `./dev check`. That needs `run_uv` to take the interpreter as a parameter.
  Undecided. Until then `tests/test_workflows.py` fails when `./dev check` runs a tool that CI does not.
- **Python floor.** `requires-python = ">=3.12"` (`pyproject.toml:9`), classifiers list 3.12 to 3.14, and ruff targets
  `py312`. Locally only 3.12 runs, so CI alone exercises 3.13 and 3.14.
- **Publish state.**
  - The remote is `origin`, `github.com/kgruel/archpin`.
  - `publish.yml` runs CI, then uploads by PyPI trusted publishing on a `v*` tag.
  - On this branch, `publish.yml` first fails unless the ref is the tag `refs/tags/v` plus `project.version`.
    `skip-existing: true` would otherwise turn a tag pushed without a version bump into a green run that uploads
    nothing. A manual dispatch from a branch, even one named `v0.1.0`, now fails the same way. `tests/test_workflows.py`
    runs the guard step against drawn tag and branch names and holds it before the build and publish steps.
  - The tag `v0.1.0` exists locally at `269622e`.
  - Not checked (no network): whether the tag is pushed, and whether 0.1.0 is on PyPI.
  - siftd does not consume the published package (Next, consumer-side gates).
- **Doc links.** The README links to `main` on GitHub (`README.md:127`, `:136-138`, `:142`), so a release page on PyPI
  shows `main`'s docs, not the release's. Undecided.
