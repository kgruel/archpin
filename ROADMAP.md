# archpin roadmap

Open items only. [CHANGELOG.md](CHANGELOG.md) records what is done. Two consumers shape the plan: siftd, which uses archpin as a dev dependency, and a multi-platform application of ten pyprojects that has mapped its rules onto archpin but has not adopted it.

## Decisions

| ID | Item | Status |
|---|---|---|
| X2 | Decide whether `Finding.kind` names are part of the contract | Undecided. Blocks no change, but must precede any rename of a kind |

Notes on X2:

- siftd keys its review lanes on `VANISHED`, `COUNT_DOWN`, `NEW` and `COUNT_UP`. Renaming `VANISHED` would move paid debt into its blocking lane.
- If kind names become contract, say so in DESIGN.md and pin `KINDS` against the Findings table in a test.

## Consumer gates (not archpin changes)

| ID | Gate | Unblocks |
|---|---|---|
| G1 | `requires-python >= 3.12` in all ten pyprojects of the second application | Installing archpin there |
| G2 | The second application packages platforms as `<app>_<platform>` | `Tree.load` over platform code. Until then use `Tree(files)` |
| G3 | siftd depends on a published archpin, not an editable local path | CI without the checkout |

## Deferred, with the trigger that revives each

| ID | Item | Revive when |
|---|---|---|
| L1 | One-pass scan: `Tree.scan(matchers) -> Mapping[str, list[Hit]]`, plus `sites(..., hits=)` | A consumer measures suite cost above a budget its owner sets. None is set |
| L2 | Public `Tree.problems(rule)` and `Tree.select(within, exclude, *, rule)` | A consumer's rules are all `Allow.check` compositions, or L1 lands |
| L3 | Function-scoped selection | A second consumer needs it. Today a qualname check plus a `Door` anchor does it |
| L4 | Review lanes on `Report` (`VANISHED` and `COUNT_DOWN` pending, the rest blocking) | A second consumer adopts an owner-edit gate |
| L5 | Teeth helper for planted-violation tests | Two consumers' copies diverge |
| L6 | Port hand-rolled invariant tests from related libraries | Before L2 or L3 is designed. A port is the second consumer they wait for |

Notes:

- L1: each `sites()` call walks again, 0.12 to 0.22 s per call ([DESIGN.md, Cost](DESIGN.md#cost)). Keys and per-matcher descent stay unchanged.
- L2: rewrite the built-in rules on the two methods, which removes their reach into private helpers. Keep the hit and module-path helpers private.
- L3: must report `DECLARATION` when no scope matches, which a matcher combinator cannot. Must not touch the key grammar.
- L4: env-var policy stays with the consumer.
- L5: assert what the plant adds, never a clean base.

## Release hygiene

| ID | Item | Status |
|---|---|---|
| R1 | CI runs a different check than `./dev check` | Undecided. CI runs ty and ruff over the whole project and Python 3.12 to 3.14. `./dev check` runs `src/`, `tests/` and `examples/` on 3.12 only. `tests/test_workflows.py` fails when `./dev check` runs a tool CI does not. Neither runs the opt-in parity lane, `./dev parity`. Simplest fix: CI runs `./dev check`, with the interpreter as a parameter of `run_uv` |
| R2 | Local runs cover only Python 3.12 | CI alone exercises 3.13 and 3.14 |
| R3 | Unverified publish state (no network) | Check whether tag `v0.1.0` is pushed and whether 0.1.0 is on PyPI |
| R4 | README links point at `main` on GitHub | Undecided. A PyPI release page shows `main`'s docs, not the release's |
| R5 | Shared CHANGELOG heading convention across related libraries | Undecided |

## Non-goals

- `Report.as_allow()`, or treating `"TODO"` as blank. A printer would become an accept flag ([DESIGN.md, The ledger](DESIGN.md#the-ledger)). A consumer printer that emits `Exempt("")` covers the need.
- Flat-layout loading in `Tree.load`. It bakes a legacy layout into the library. Package the platforms (G2).
- Everything in DESIGN.md under [Limits](DESIGN.md#limits-and-where-the-work-goes-instead) and [Not in v0.1](DESIGN.md#not-in-v01).
