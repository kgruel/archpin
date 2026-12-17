# archpin API reference

The public surface is `archpin.__all__` (21 names). The submodules `_ledger`, `_match`, `_rules` and `_tree` are private. `tests/test_docs.py` fails when a name in `__all__`, or a public method or property of a public class, has no heading here, or when a heading names nothing public. `tests/test_docs_archpin.py` fails when a public submodule appears.

Semantics, invariants, the key grammar and the finding table are in [DESIGN.md](../DESIGN.md). For tasks, see [guide.md](guide.md).

- A problem in the checked code is a finding, not an exception. Exceptions come from malformed arguments and from your own matcher.
- Patterns in `within=`, `exclude=` and layer groups: `a.b` is that module, and `a.b.*` is it and every module below. A `forbid=` or `only=` entry covers itself and every dotted name below it.

## Trees

### `Tree`

```python
Tree(files: Iterable[tuple[str, str, str | bytes]])
```

Every Python source of one or more packages, parsed once. Takes `(module, path, source)` triples. Use it to name modules yourself, for example for several same-named `tests/` directories. `load` and `from_sources` build the triples for you.

- A `str` source is parsed as given. A `bytes` source is decoded as Python decodes a file: PEP 263 cookie, else UTF-8.
- A source that does not decode or parse is kept as a module with no AST, and every rule reports it as `UNPARSABLE`. Its text still counts in `lines()`. Bytes that do not decode are read as UTF-8 with replacement characters.
- A module is a package when the last part of its path, split on `/` or `\`, is `__init__.py`.

| Attribute | Type | Meaning |
|---|---|---|
| `modules` | `frozenset[str]` | Every module name, unparsable ones included. |

Raises `ValueError` when two triples name the same module.

#### `Tree.load`

```python
Tree.load(*packages: Path, repo: Path) -> Tree
```

Parses every `*.py` file under each package directory, skipping `__pycache__`. No `__init__.py` is required. The module name is the directory's name plus the relative parts. Pass `src/app`, not `src`. Paths in findings and `lines()` are POSIX paths relative to `repo`. `str` arguments work.

Raises:

- `ValueError` when a package is not a directory, when a file is not under `repo`, or when two files yield one module name.
- `OSError` when a file cannot be read.

#### `Tree.from_sources`

```python
Tree.from_sources(sources: Mapping[str, str]) -> Tree
```

A tree from source text keyed by POSIX path relative to the import root. `"pkg/__init__.py"` is `pkg`, and `"pkg/mod.py"` is `pkg.mod`. Findings and `lines()` report the keys as paths.

Raises `ValueError` for two keys that name one module, and for a key that is not a relative `.py` path of dot-free, non-empty parts.

#### `Tree.lines`

```python
Tree.lines(self, *, code: bool = False) -> Mapping[str, int]
```

Line count per source path. `code=False` counts physical lines. `code=True` counts lines that hold a token other than a comment, so docstrings count. A source that does not tokenize falls back to physical lines. Returns a fresh `dict`.

#### `Tree.edges`

```python
Tree.edges(self, kinds: frozenset[Kind] = RUNTIME) -> list[Edge]
```

One `Edge` per imported name, plus literal `import_module` and `__import__` calls, filtered to `kinds`. Sorted by `(module, path, line, target, name, kind, scope)`. Relative imports are resolved.

#### `Tree.hits`

```python
Tree.hits(self, match: Matcher | MatchFn, *, within: Iterable[str] = (), exclude: Iterable[str] = ()) -> list[Hit]
```

One `Hit` per label that `match` returns in the selected modules, sorted. All modules when `within` is empty. `if TYPE_CHECKING:` bodies are included. A plain function is wrapped as `Matcher(fn)`. Unparsable modules contribute nothing, and a `within` or `exclude` pattern that matches nothing is not reported here. The rules report both. Matcher exceptions propagate.

### `Edge`

```python
Edge(module: str, scope: str, target: str, name: str | None, kind: Kind, path: str, line: int)
```

One import of `target` by `module`, at `path:line`. Frozen and hashable, not orderable.

| Field | Meaning |
|---|---|
| `module` | Importing module. |
| `scope` | Qualname of the innermost enclosing def or class, or `<module>`. |
| `target` | The absolute module the statement reaches. |
| `name` | What `from target import name` takes. `None` for `import target`. `"*"` for a star import. |
| `kind` | An import kind. |
| `path`, `line` | Source path and line. |

### `Hit`

```python
Hit(module: str, scope: str, label: str, path: str, line: int)
```

One match: `label` at `path:line`, inside `scope` of `module`. Frozen, hashable, orderable.

### `Scope`

```python
Scope(module: str, path: str, qualname: str, source: str, docstrings: frozenset[int])
```

Where a node sits, as a matcher sees it. Compared by identity. One walk shares one `Scope` object across every node of a qualname.

| Field | Meaning |
|---|---|
| `module`, `path` | The module and its source path. |
| `qualname` | Innermost enclosing def or class, or `<module>`. |
| `source` | The module's text, for `ast.get_source_segment(scope.source, node)`. |
| `docstrings` | Node ids of the module's docstrings. Use `is_docstring`. |

#### `Scope.is_docstring`

```python
Scope.is_docstring(self, node: ast.AST) -> bool
```

True for the string node that is the first statement of a module, class or function.

### `Kind`

```python
Kind = Literal["eager", "lazy", "typing", "dynamic"]
```

How an import edge executes. Definitions are in [DESIGN.md](../DESIGN.md#invariants).

### `RUNTIME`

```python
RUNTIME: frozenset[Kind] = frozenset({"eager", "lazy", "dynamic"})
```

The default `kinds` of `Tree.edges`, `imports` and `layers`.

### `ALL`

```python
ALL: frozenset[Kind] = frozenset({"eager", "lazy", "dynamic", "typing"})
```

Every kind.

### `literal_text`

```python
literal_text(node: ast.AST) -> str | None
```

The static text of a string constant, or an f-string's constant segments joined. `None` for anything else, bytes included. An f-string of only interpolations gives `""`.

## Matchers

### `Matcher`

```python
Matcher(find: MatchFn, descend: bool = False)
```

A site predicate. `find(node, scope)` returns a `str` label, an iterable of labels, or `None`. Each label is one hit. A `str` is never iterated. After a match the walk stops at the node unless `descend` is true. An empty iterable is no match, and the walk continues. Frozen. Calling a `Matcher` calls `find`.

### `call_to`

```python
call_to(*names: str) -> Matcher
```

A call to any of `names` as `f()` or `x.f()` on any receiver, labelled by the name. A rename of a name (`from m import f as g`) is also a hit. Descends.

### `literal`

```python
literal(regex: str | re.Pattern[str], *, label: str) -> Matcher
```

A string constant or f-string whose `literal_text` matches `regex` under `re.search`. Docstrings never count. Stops at a match. Raises `re.error` for an invalid `regex`.

### `ref_to`

```python
ref_to(*names: str) -> Matcher
```

Any reference to one of `names`: a bare name in any context, an attribute, or the last dotted part of an `import` or `from` alias. Labelled by the name. Descends, so the receiver of a matched attribute is still walked.

### `COMPUTED_IMPORT`

```python
COMPUTED_IMPORT: Matcher  # descend=True
```

An import no edge can describe, labelled by the function name. The cases are listed in [DESIGN.md](../DESIGN.md#diagnostics-and-computed-imports). Matching is by callee name on any receiver. `imports` and `layers` run it for `allow_computed=`.

## Rules

Each rule returns a `Report` and includes the tree's `UNPARSABLE` and `UNRESOLVABLE` findings. A malformed declaration is a `DECLARATION` finding, including a wrongly typed `Exempt.why`, `Exempt.count`, `Door.why`, `Door.count` or `Allow.pin`. An `Allow.entries` or `doors=` that is not a mapping raises `TypeError`.

### `sites`

```python
sites(tree: Tree, match: Matcher | MatchFn, *, rule: str, fix: str, allow: Allow = Allow(),
      doors: Mapping[str, Door] | None = None, per: Literal["scope", "module"] = "scope",
      within: Iterable[str] = (), exclude: Iterable[str] = ()) -> Report
```

Counts every site `match` labels and holds the counts exactly against `doors` and `allow`.

- Keys are `module::qualname[label]`, or `module[label]` with `per="module"`. Any other `per` keys per scope.
- Counts include `if TYPE_CHECKING:` bodies.
- `Report.examined` is the number of selected modules. `Report.found` is `{key: count}`. A key's `where` is its first hit's `path:line` in sorted order.
- `DECLARATION` for a `within` or `exclude` pattern that matches no module, and for a selection that leaves none.
- `fix` is prepended to the ledger's instruction on `NEW`, an exemption's `COUNT_UP`, and a door's `COUNT_UP` and `COUNT_DOWN`.

### `imports`

```python
imports(tree: Tree, *, rule: str, within: Iterable[str], fix: str, forbid: Iterable[str] = (),
        only: Iterable[str] | None = None, stdlib: bool = True, kinds: frozenset[Kind] = RUNTIME,
        allow: Allow = Allow(), exclude: Iterable[str] = (), allow_computed: Allow | None = None) -> Report
```

Imports by the selected modules that `forbid` names, or that `only` does not.

- `within` is required. An empty iterable selects every module.
- `stdlib=True` admits any `sys.stdlib_module_names` root under `only`.
- `from pkg import name` is checked as `pkg.name` when `pkg` is a strict parent of an entry. With `only=["app.api"]`, `from app import Config` is reported as `app.Config`.
- Keys are `module -> imported`, counted once per pair.
- `allow_computed` is the allowlist for computed imports. When `None`, they are checked against an empty allowlist if `only` is given, and ignored if only `forbid` is given.
- `DECLARATION` when neither `forbid` nor `only` is given, plus the selection declarations of `sites`.
- `Report.found` holds the import keys and the computed-import keys.

### `layers`

```python
layers(tree: Tree, *, rule: str, groups: Mapping[str, Iterable[str]], may_import: Mapping[str, Iterable[str]],
       kinds: frozenset[Kind] = RUNTIME, allow: Allow = Allow(), allow_computed: Allow = Allow()) -> Report
```

Every module belongs to one group. A group imports only itself and what `may_import` lists. The group graph is acyclic.

- A group absent from `may_import` may import only itself.
- `DECLARATION` for a tied pattern, or a name in `may_import` that is not a group.
- `CYCLE` names the loop in `may_import` direction.
- `UNGROUPED` for each module in no group, and once per edge into an ungrouped module of the tree's own top-level packages. Edges that leave those packages, and a module's import of itself, are ignored.
- Violating edges are keyed `module -> target module`.
- `Report.examined` is the number of modules in the tree. There is no `within` or `exclude`.

## Ledger and reports

### `Exempt`

```python
Exempt(why: str, count: int = 1, ref: str | None = None)
```

Debt: a site that may break the rule exactly `count` times. Frozen. `ref` is a pointer for the reader and is never read. A non-`str` `why` or non-`int` `count` (a `bool` included) is a `DECLARATION`. An entry whose `count` is not an `int` is left out of the sum, and the `PIN` check waits until every count is an `int`.

### `Door`

```python
Door(why: str, count: int = 1, ref: str | None = None)
```

A permanent owner, found exactly `count` times, and why it is the owner. Frozen. Pass it as `doors=`, never inside an `Allow`. It does not count toward the pin. `ref` is a pointer for the reader and is never read. A non-`str` `why` or non-`int` `count` (a `bool` included) is a `DECLARATION`, and a blank `why` is `BLANK_WHY`. `MISSING_DOOR` repeats the `why`.

### `Allow`

```python
Allow(pin: int = 0, entries: Mapping[str, Exempt] = {})
```

Exemptions keyed by site key, plus a `pin` equal to the sum of every `Exempt.count`. Frozen. `entries` is held as given, not copied. The default tolerates nothing.

#### `Allow.check`

```python
Allow.check(self, found: Mapping[str, int], *, rule: str, fix: str,
            doors: Mapping[str, Door] | None = None, where: Mapping[str, str] | None = None) -> Report
```

Holds any counted population against this allowlist and `doors`. Keys with a count of 0 are dropped first.

- `where` maps a key to the location its `NEW`, `COUNT_UP` and `COUNT_DOWN` findings report. Otherwise they report `found population`.
- Raises `TypeError` when `entries` is not a mapping, or `doors` is neither `None` nor a mapping.
- Never produces `UNPARSABLE` or `UNRESOLVABLE`.

| Declared | Found 0 | Found fewer | Found more | Not declared, found n |
|---|---|---|---|---|
| `Exempt(count=c)` | `VANISHED` | `COUNT_DOWN` | `COUNT_UP` | |
| `Door(why, count=c)` | `MISSING_DOOR` | `COUNT_DOWN` | `COUNT_UP` | |
| nothing | | | | `NEW` |

It also reports `PIN` when `pin` is not the sum of the counts, `BLANK_WHY`, and `DECLARATION` for an entry that is not an `Exempt`, a door that is not a `Door`, a count below 1, a key declared as both, or a wrongly typed field. An ill-typed `pin` is keyed `pin`, and the fixes then compute their pin edits from the sum of the counts.

### `Finding`

```python
Finding(rule: str, kind: str, key: str, where: str, detail: str, fix: str)
```

One finding. Frozen. `kind` is one of the kinds in the Findings table in [DESIGN.md](../DESIGN.md#findings). `where` is `path:line` for a code site, a bare path for an ungrouped module, `found population` for an `Allow.check` key without `where`, or the declaration at fault.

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

One rule's result. Frozen. `findings` are sorted by kind order, then key, where and detail. `examined` counts modules for the three rules and keys for `Allow.check`.

#### `Report.keys`

```python
Report.keys(self, kind: str | None = None) -> set[str]
```

The keys of every finding, or of the findings of one kind. An unknown kind gives an empty set.

#### `Report.render`

```python
Report.render(self) -> str
```

A header line, `archpin '<rule>': <status> (examined <n>)`, and four lines per finding. Not a contract. Read `findings`, `keys()` and `found` instead of parsing it.

#### `Report.check`

```python
Report.check(self) -> None
```

Raises `AssertionError(self.render())` when there is any finding. Sets `__tracebackhide__` for pytest, and needs nothing from pytest.
