# archpin API reference

Read from the source at `269622e` plus the changes under Unreleased in CHANGELOG.md. The public surface is `archpin.__all__` (21 names). The submodules `_ledger`,
`_match`, `_rules` and `_tree` are private. `tests/test_docs.py` fails when a name in `__all__` has no heading here,
when a heading names nothing public, or when a submodule without a leading underscore appears.

[DESIGN.md](../DESIGN.md) holds the semantics, invariants and finding table. The key grammar, the one stable contract,
is in [On-disk formats and key grammar](../DESIGN.md#on-disk-formats-and-key-grammar).

- **Problems in the checked code are findings, not exceptions.** A rule returns a `Report`. Exceptions come from
  malformed arguments (each entry lists its own) and from your own matcher.
- **Patterns** (`within=`, `exclude=`, layer groups): `a.b` is exactly that module, and `a.b.*` is it and every module
  below. `forbid=` and `only=` entries differ. An entry covers itself and every dotted name below it, with no `.*`.

## Trees

### `Tree`

```python
Tree(files: Iterable[tuple[str, str, str | bytes]])
```

Every Python source of one or more packages, parsed once. The constructor takes `(module, path, source)` triples. `load`
and `from_sources` build them for you.

- A `str` source is parsed as given. A `bytes` source is decoded as Python decodes a file: PEP 263 cookie, else UTF-8,
  with universal newlines.
- A source that does not decode or parse is kept as a module with no AST and becomes an `UNPARSABLE` finding on
  every rule. That includes a coding cookie naming a non-text codec such as `hex`, and `RecursionError` from
  `ast.parse`. Its text still counts in `lines()`. Bytes that do not decode are read as UTF-8 with replacement
  characters.
- `ast.parse` runs on the interpreter that runs the tests, with no `feature_version`. Newer syntax is `UNPARSABLE`:
  `type A[T = int] = list[T]` (3.13) fails on 3.12.
- A module is a package when the last part of its path, split on `/` or `\`, is `__init__.py`. That decides how
  its relative imports resolve, so `str(path)` works on Windows too.
- Edges are computed at construction. A relative import past the top of its package is an `UNRESOLVABLE` finding on
  every rule.

| Attribute | Type | Meaning |
|---|---|---|
| `modules` | `frozenset[str]` | Every module name, unparsable ones included. |

Raises `ValueError` when two triples name the same module. The message names both paths and the remedy.

The constructor is a supported entry point. Call it to name the modules yourself, for example to put several
same-named `tests/` directories in one tree under distinct names. Over the same triples it builds the tree
`from_sources` builds (`tests/test_properties.py`, `test_tree_from_files_matches_from_sources`).

#### `Tree.load`

```python
Tree.load(*packages: Path, repo: Path) -> Tree
```

Parses every `*.py` file under each package directory, skipping paths with a `__pycache__` part.

- The module name is the directory's own name plus the relative parts. `src/app/cli/main.py` under package `src/app` is
  `app.cli.main`, and `__init__.py` names its directory. Pass `src/app`, not `src`, which names every module
  `src.app...`.
- No `__init__.py` is required. Every directory below a package is walked.
- Paths in findings and `lines()` are POSIX paths relative to `repo`.
- Files are read as bytes, never imported.
- `str` arguments work. Both are passed through `Path(...).resolve()`.

Raises:

- `ValueError` when a package is not a directory.
- `ValueError` from `pathlib` when a file is not under `repo`.
- `ValueError` when two files yield one module name, such as two loaded directories both named `tests`.
- `OSError` when a file cannot be read.

#### `Tree.from_sources`

```python
Tree.from_sources(sources: Mapping[str, str]) -> Tree
```

A tree from source text keyed by POSIX path relative to the import root. `"pkg/__init__.py"` is package `pkg`, and
`"pkg/mod.py"` is `pkg.mod`. The keys are the paths that findings and `lines()` report. Use it for skeletons and planted
violations in tests.

Raises `ValueError` for two keys that name one module, and for a key that is not a relative `.py` path of dot-free,
non-empty parts: `/abs.py`, `a\b.py`, `../m.py`, `pkg/a.b.py`, `__init__.py` alone.

#### `Tree.lines`

```python
Tree.lines(self, *, code: bool = False) -> Mapping[str, int]
```

Line count per source path. `code=False` counts physical lines. `code=True` counts lines that hold a token other than a
comment, so blank and comment-only lines drop out and docstrings count. A source that does not tokenize falls back to
physical lines. Returns a fresh `dict` per call.

#### `Tree.edges`

```python
Tree.edges(self, kinds: frozenset[Kind] = RUNTIME) -> list[Edge]
```

One `Edge` per imported name in every import statement, plus literal `import_module("a.b")` and `__import__("a.b")`
calls, filtered to `kinds`.

- Relative imports are resolved against the module's package.
- `from base import name` yields target `base.name` when that is a module of the tree, else target `base` with `name`
  set.
- A literal `__import__("a", fromlist=["b"])` is read as `from a import b`. Its kind is `dynamic`, or `typing` under `if
  TYPE_CHECKING:`.
- Sorted by `(module, path, line, target, name, kind, scope)`, independent of source order.

The default omits `typing`. Pass `ALL` to include `if TYPE_CHECKING:` imports.

#### `Tree.hits`

```python
Tree.hits(self, match: Matcher | MatchFn, *, within: Iterable[str] = (), exclude: Iterable[str] = ()) -> list[Hit]
```

Every node `match` labels in the selected modules (all modules when `within` is empty), sorted.

- One `Hit` per label returned, so one node can count several times.
- A plain function is wrapped as `Matcher(fn)`, which stops descending at a match.
- `if TYPE_CHECKING:` bodies are included.
- Unparsable modules contribute nothing, and `hits()` does not say so. The rules add `UNPARSABLE`.
- A `within` or `exclude` pattern that matches nothing is not reported here. The rules report it as `DECLARATION`.

Exceptions raised by the matcher propagate.

### `Edge`

```python
Edge(module: str, scope: str, target: str, name: str | None, kind: Kind, path: str, line: int)
```

One import of `target` by `module`, at `path:line`. Frozen, hashable, not orderable.

| Field | Meaning |
|---|---|
| `module` | Importing module. |
| `scope` | Qualname of the innermost enclosing def or class, or `<module>`. |
| `target` | The absolute module the statement reaches, relative imports resolved. |
| `name` | What the statement takes from `target` (`from target import name`); `None` when `target` itself is imported. `"*"` for a star import. |
| `kind` | `eager`, `lazy`, `typing` or `dynamic`. |
| `path`, `line` | Source path (as the tree reports it) and line. |

### `Hit`

```python
Hit(module: str, scope: str, label: str, path: str, line: int)
```

One match: `label` at `path:line`, inside `scope` of `module`. Frozen, hashable, orderable by field order.

### `Scope`

```python
Scope(module: str, path: str, qualname: str, source: str, docstrings: frozenset[int])
```

Where a node sits, as a matcher sees it. archpin builds it and passes it to matchers.

| Field | Meaning |
|---|---|
| `module`, `path` | The module and its source path. |
| `qualname` | Innermost enclosing def or class (`Cls.meth`, `outer.inner`), or `<module>`. A def's decorators and defaults belong to the def. |
| `source` | The module's full text, for `ast.get_source_segment(scope.source, node)`. |
| `docstrings` | Node ids of the module's docstrings; use `is_docstring`. |

Compared by identity (`eq=False`). One walk shares one `Scope` object across every node of a qualname.

#### `Scope.is_docstring`

```python
Scope.is_docstring(self, node: ast.AST) -> bool
```

True for the string node that is the first statement of a module, class or function. Any other bare string statement is
not.

### `Kind`

```python
Kind = Literal["eager", "lazy", "typing", "dynamic"]
```

How an import edge executes. It is a `typing.Literal` alias for annotations, not a set.

| Kind | Where |
|---|---|
| `eager` | Module level, and class bodies outside any def. |
| `lazy` | Inside a def, a class body nested in it included. |
| `typing` | The body of `if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`, defs in it included; the `else` branch keeps the outer kind. |
| `dynamic` | A literal absolute `import_module`/`__import__` call outside `TYPE_CHECKING`. |

### `RUNTIME`

```python
RUNTIME: frozenset[Kind] = frozenset({"eager", "lazy", "dynamic"})
```

The default `kinds` of `Tree.edges`, `imports` and `layers`. Omits `typing`.

### `ALL`

```python
ALL: frozenset[Kind] = frozenset({"eager", "lazy", "dynamic", "typing"})
```

Every kind.

### `literal_text`

```python
literal_text(node: ast.AST) -> str | None
```

The static text of a string constant, or an f-string's constant segments joined. Returns `None` for anything else, bytes
included. An f-string of only interpolations gives `""`. Use it in custom matchers.

## Matchers

### `Matcher`

```python
Matcher(find: MatchFn, descend: bool = False)
```

A site predicate and its descent policy. `find(node, scope)` returns a label (`str`), an iterable of labels, or `None`.
Each label is one hit. A `str` is one label and is never iterated. After a match the walk stops at the node unless
`descend` is true. An empty iterable is no match, and the walk continues. Frozen. Calling a `Matcher` calls `find`.

A plain function passed as a matcher becomes `Matcher(fn)`, which stops at a match. A call nested in the argument of a
matched call is then invisible.

### `call_to`

```python
call_to(*names: str) -> Matcher
```

A call to any of `names` as `f()` or `x.f()` on any receiver, labelled by the name. Importing a name under another name
(`from m import f as g`, `import m.f as g`) is also a hit, because calls through `g` cannot be seen. An identity rename
(`f as f`) is not. Descends: `f(f(x))` is two hits.

### `literal`

```python
literal(regex: str | re.Pattern[str], *, label: str) -> Matcher
```

A string constant or f-string whose static text (`literal_text`) matches `regex` under `re.search`, labelled `label`.
Docstrings never count. Every other string does, help text and error messages included. Stops at a match, so a matching
f-string counts once. Raises `re.error` for an invalid `regex`.

### `ref_to`

```python
ref_to(*names: str) -> Matcher
```

Any reference to one of `names`: a bare name in any context (load, store, del), an attribute (`x.name`), or an imported
name (the last dotted part of an `import` or `from` alias). Labelled by the name. Descends, so the receiver of a matched
attribute is still walked.

### `COMPUTED_IMPORT`

```python
COMPUTED_IMPORT: Matcher  # descend=True
```

An import no edge can describe, labelled by the function's name:

- `import_module` or `__import__` with a non-literal or relative target;
- `__import__` with a `level`, a non-literal `fromlist`, or `*` or `**` arguments;
- any `spec_from_file_location`;
- a rename of any of those three.

Matching is by callee name on any receiver. `imports` and `layers` run it for `unresolved=`.

## Rules

Each rule returns a `Report`. A malformed declaration is a `DECLARATION` finding, including a wrongly typed
`Exempt.why`, `Exempt.count`, `Door.count` or `Allow.pin`. An `Allow.entries` or `doors=` that is not a mapping is an
argument error and raises `TypeError`. Every rule includes the tree's `UNPARSABLE` and `UNRESOLVABLE` findings. No allowlist can
hold them.

### `sites`

```python
sites(tree: Tree, match: Matcher | MatchFn, *, rule: str, fix: str, allow: Allow = Allow(),
      doors: Mapping[str, Door] | None = None, per: Literal["scope", "module"] = "scope",
      within: Iterable[str] = (), exclude: Iterable[str] = ()) -> Report
```

Counts every site `match` labels and holds the counts exactly against `doors` and `allow`.

- Keys are `module::qualname[label]`, or `module[label]` with `per="module"`. Any other value of `per` keys per scope,
  and nothing validates it.
- Counts include `if TYPE_CHECKING:` bodies, because `sites` calls the public `hits()`.
- `where` for a key is its first hit's `path:line` in sorted order.
- `Report.examined` is the number of selected modules. `Report.found` is `{key: count}`.
- `DECLARATION` for a `within` or `exclude` pattern that matches no module, and for a selection that leaves no module .
- `fix` is prepended to the ledger's own instruction on `NEW`, on an exemption's `COUNT_UP`, and on a door's `COUNT_UP`
  and `COUNT_DOWN`.

### `imports`

```python
imports(tree: Tree, *, rule: str, within: Iterable[str], fix: str, forbid: Iterable[str] = (),
        only: Iterable[str] | None = None, stdlib: bool = True, kinds: frozenset[Kind] = RUNTIME,
        allow: Allow = Allow(), exclude: Iterable[str] = (), unresolved: Allow | None = None) -> Report
```

Imports by the selected modules that `forbid` names, or that `only` does not.

- `within` is required. An empty iterable selects every module.
- An entry covers itself and every dotted name below it, so `only=["app"]` admits `app._private`.
- A `forbid` or `only` entry that names no module is not reported, unlike a `within` or `exclude` pattern. After the
  forbidden module is renamed, the rule checks nothing.
- `from pkg import name` is checked as `pkg.name` when `pkg` is a strict parent of some entry. With `only=["app.api"]`,
  `from app import Config` is reported as `app.Config`.
- `from pkg import *` is reported when a `forbid` entry lies below `pkg`. archpin does not read `__all__` .
- `stdlib=True` admits any `sys.stdlib_module_names` root under `only`.
- Keys are `module -> imported`, counted once however many statements repeat the import.
- Computed imports in the selection are held against `unresolved`. When `unresolved` is `None`, they are checked against
  an empty allowlist if `only` is given, and ignored if only `forbid` is given. As in `layers`, one under
  `if TYPE_CHECKING:` counts only when `kinds` includes `typing`, and `kinds` filters no other computed import.
- `DECLARATION` when neither `forbid` nor `only` is given, plus the selection declarations of `sites`.
- `Report.found` holds the reported import keys and the computed-import keys.

### `layers`

```python
layers(tree: Tree, *, rule: str, groups: Mapping[str, Iterable[str]], may_import: Mapping[str, Iterable[str]],
       kinds: frozenset[Kind] = RUNTIME, allow: Allow = Allow(), unresolved: Allow = Allow()) -> Report
```

Every module belongs to one group; a group imports only itself and what `may_import` lists; the group graph is acyclic.

- A module's group is its most specific pattern. An exact pattern beats a subtree, and a deeper subtree beats a
  shallower one. A tie is a `DECLARATION` on that module.
- A group absent from `may_import` may import only itself. A name in `may_import` that is not a group is a
  `DECLARATION`.
- `CYCLE` names the loop in `may_import` direction, once whatever the declaration order.
- `UNGROUPED` for each module in no group, and once per edge into an ungrouped module under the tree's own top-level
  packages. Edges to other roots and a module's import of itself are ignored.
- Violating edges are keyed `module -> target module`. The detail names both groups and what the source may import.
- Every computed import must be declared in `unresolved`, whatever `kinds` is. One under `if TYPE_CHECKING:` counts
  only when `kinds` includes `typing`; `kinds` filters nothing else here. The default is an empty allowlist.
- `Report.examined` is the number of modules in the tree. There is no `within` or `exclude`.

## Ledger and reports

### `Exempt`

```python
Exempt(why: str, count: int = 1, ref: str | None = None)
```

Debt: a site that may break the rule exactly `count` times, and why. Frozen. `ref` is a pointer for the reader, such as
a doc. archpin never reads it. `BLANK_WHY` fires only when `why.strip()` is empty. Any other text, `"TODO"` included,
passes. A non-`str` `why` or a non-`int` `count` (a `bool` included) is a `DECLARATION` when a rule reads the entry. An
entry whose `count` is not an `int` is left out of the sum and held against nothing, and the `PIN` check waits until
every count is an `int`.

### `Door`

```python
Door(count: int = 1)
```

A permanent owner: the place the rule's subject must live, found exactly `count` times. Pass it as `doors=`, never
inside an `Allow`. It does not count toward the pin.

### `Allow`

```python
Allow(pin: int = 0, entries: Mapping[str, Exempt] = {})
```

Exemptions keyed by site key, plus a pin that must equal the sum of every `Exempt.count`. Frozen. `entries` is held as
given, not copied. The default `Allow()` tolerates nothing. A rule or `Allow.check` that reads an `entries` that is
not a mapping raises `TypeError`.

#### `Allow.check`

```python
Allow.check(self, found: Mapping[str, int], *, rule: str, fix: str,
            doors: Mapping[str, Door] | None = None, where: Mapping[str, str] | None = None) -> Report
```

Holds any counted population against this allowlist and `doors`: code sites, edges you filtered yourself, fixtures,
rows, file names.

- Keys with a count of 0 are dropped first. `examined` and `found` are the remaining population.
- `where` maps a key to the location that its `NEW`, `COUNT_UP` and `COUNT_DOWN` findings report. A key without one
  reports `found population`.
- Raises `TypeError` when `doors` is neither `None` nor a mapping.
- Produces ledger kinds only, never `UNPARSABLE` or `UNRESOLVABLE`. A population you computed from a `Tree` is blind to
  unparsable modules unless a built-in rule runs on the same tree.

The ledger it applies:

| Declared | Found 0 | Found fewer | Found more | Not declared, found n |
|---|---|---|---|---|
| `Exempt(count=c)` | `VANISHED` | `COUNT_DOWN` | `COUNT_UP` | |
| `Door(count=c)` | `MISSING_DOOR` | `COUNT_DOWN` | `COUNT_UP` | |
| nothing | | | | `NEW` |

The check also reports:

- `PIN` when `pin` is not the sum of every `Exempt` entry's `count`, a count below 1 included.
- `BLANK_WHY`.
- `DECLARATION` for an entry that is not an `Exempt`, a door that is not a `Door`, a count below 1, a key declared both
  ways, or a wrongly typed field: `Exempt.why` not a `str`, `Exempt.count`, `Door.count` or `pin` not an `int`. A `bool`
  is not an `int` here. An ill-typed `pin` is keyed `pin`, and the fixes compute their pin edits from the counts' sum.

Each fix computes its pin arithmetic from the declared pin alone, so the pin edits of two findings do not compose. After
the entry edits, the next run's `PIN` finding gives the total.

### `Finding`

```python
Finding(rule: str, kind: str, key: str, where: str, detail: str, fix: str)
```

One finding. Frozen. `kind` is one of the twelve kinds in the Findings table in DESIGN.md, in report order. `where` is:

- `path:line` for a code site;
- a bare path for an ungrouped module;
- `found population` for an `Allow.check` key given no `where`;
- otherwise the declaration at fault: `allowlist`, `unresolved allowlist`, `doors`, `allowlist and doors`, `rule
  declaration` or `may_import`.

Kinds by producer:

| Kind | `sites` | `imports` | `layers` | `Allow.check` |
|---|---|---|---|---|
| `UNPARSABLE`, `UNRESOLVABLE` | yes | yes | yes | no |
| `DECLARATION` | yes | yes | yes | yes (`pin`, `entries` and `doors` only) |
| `UNGROUPED`, `CYCLE` | no | no | yes | no |
| `NEW`, `COUNT_UP`, `COUNT_DOWN`, `VANISHED`, `PIN`, `BLANK_WHY` | yes | yes | yes | yes |
| `MISSING_DOOR` | yes | no | no | yes |

### `Report`

```python
Report(rule: str, examined: int, findings: tuple[Finding, ...], found: Mapping[str, int] = {})
```

One rule's result. Frozen. `findings` are sorted by kind order, then key, where and detail, independent of source order.
`examined` counts modules for the three rules and keys for `Allow.check`.

#### `Report.keys`

```python
Report.keys(self, kind: str | None = None) -> set[str]
```

The keys of every finding, or of the findings of one kind. An unknown kind gives an empty set.

#### `Report.render`

```python
Report.render(self) -> str
```

A header line and four lines per finding (kind and key, `at:`, detail, `fix:`). It is not a contract (DESIGN.md). Read
`findings`, `keys()` and `found` instead of parsing it. The header reads `archpin '<rule>': <status> (examined <n>)`.

#### `Report.check`

```python
Report.check(self) -> None
```

Raises `AssertionError(self.render())` when there is any finding, and returns `None` otherwise. Sets `__tracebackhide__`
for pytest and needs nothing from pytest.
