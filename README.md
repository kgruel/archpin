# archpin

Architecture rules and exact shrink-only debt pins for Python packages, written as ordinary tests.

A rule states where something lives: "every site that decodes vectors goes through one loader", "the CLI never imports storage", "every module belongs to a layer". `archpin` parses your package once with `ast.parse` and compares the real population to what the test declares. It never imports or runs the code it checks, and it has no runtime dependencies.

- Permanent owners (`Door`) stay separate from tolerated debt (`Exempt` inside `Allow`).
- Debt is exact. Growing it takes two visible edits, and paying it down fails until the ledger follows.
- `Report.check()` raises `AssertionError` with every finding and its fix. It needs no config file, no baseline file and no particular test runner.

## Install

Python 3.12 or newer.

```bash
uv add --dev archpin    # or: pip install archpin
```

## Example

```python not-runnable: it loads src/app from the checkout that holds this test file
from pathlib import Path

from archpin import Door, Tree, call_to, imports, sites

ROOT = Path(__file__).resolve().parents[1]
TREE = Tree.load(ROOT / "src" / "app", repo=ROOT)


def test_one_decoder():
    sites(
        TREE,
        call_to("frombuffer"),
        rule="one vector decoder",
        doors={"app.storage.vectors::load[frombuffer]": Door("the one loader decodes stored vectors")},
        fix="read vectors through app.storage.vectors.load",
    ).check()


def test_cli_does_not_import_storage():
    imports(TREE, rule="cli is thin", within=["app.cli.*"], forbid=["app.storage"], fix="call app.api").check()
```

## Documentation

- [docs/guide.md](https://github.com/kgruel/archpin/blob/v0.1.0/docs/guide.md): how to pin imports, layers, doors and debt, and how to test your rules.
- [docs/api.md](https://github.com/kgruel/archpin/blob/v0.1.0/docs/api.md): every public name.
- [DESIGN.md](https://github.com/kgruel/archpin/blob/v0.1.0/DESIGN.md): semantics, key grammar, findings, limits.
- [ROADMAP.md](https://github.com/kgruel/archpin/blob/v0.1.0/ROADMAP.md): open items.

MIT license. See [LICENSE](https://github.com/kgruel/archpin/blob/v0.1.0/LICENSE).
