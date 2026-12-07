"""Invariant 1, grammar coverage: every statement list the grammar has is walked.

The set of (node class, field) pairs that hold statements is derived from the running
interpreter's `ast` module, not typed by hand. Each pair needs a template that plants an import
and a call in exactly that field; a construct a future Python adds fails here until it has one.
"""

import ast
import inspect
import re

import pytest

from ratchets import ALL, Tree, call_to, sites


def statement_list_fields() -> set[tuple[str, str]]:
    found = set()
    for name, cls in vars(ast).items():
        if not (inspect.isclass(cls) and issubclass(cls, ast.AST)) or not cls.__doc__:
            continue
        signature = cls.__doc__.splitlines()[0]
        if not signature.startswith(f"{name}("):  # abstract bases document every variant
            continue
        found.update((name, field) for field in re.findall(r"\bstmt\* (\w+)", signature))
    return found


# Interactive.body exists only in `mode="single"`, which a package source never is.
NOT_IN_A_SOURCE_FILE = {("Interactive", "body")}

# (class, field) -> (source with BODY where the planted lines go, kind, scope). BODY is replaced by
# an import and a call at the indentation of the marker.
TEMPLATES: dict[tuple[str, str], tuple[str, str, str]] = {
    ("Module", "body"): ("BODY", "eager", "<module>"),
    ("FunctionDef", "body"): ("def g():\n    BODY", "lazy", "g"),
    ("AsyncFunctionDef", "body"): ("async def g():\n    BODY", "lazy", "g"),
    ("ClassDef", "body"): ("class C:\n    BODY", "eager", "C"),
    ("For", "body"): ("for i in y:\n    BODY", "eager", "<module>"),
    ("For", "orelse"): ("for i in y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("AsyncFor", "body"): ("async def g():\n    async for i in y:\n        BODY", "lazy", "g"),
    ("AsyncFor", "orelse"): (
        "async def g():\n    async for i in y:\n        pass\n    else:\n        BODY",
        "lazy",
        "g",
    ),
    ("While", "body"): ("while y:\n    BODY", "eager", "<module>"),
    ("While", "orelse"): ("while y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("If", "body"): ("if y:\n    BODY", "eager", "<module>"),
    ("If", "orelse"): ("if y:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("With", "body"): ("with y:\n    BODY", "eager", "<module>"),
    ("AsyncWith", "body"): ("async def g():\n    async with y:\n        BODY", "lazy", "g"),
    ("Try", "body"): ("try:\n    BODY\nexcept E:\n    pass", "eager", "<module>"),
    ("Try", "orelse"): ("try:\n    pass\nexcept E:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("Try", "finalbody"): ("try:\n    pass\nfinally:\n    BODY", "eager", "<module>"),
    ("TryStar", "body"): ("try:\n    BODY\nexcept* E:\n    pass", "eager", "<module>"),
    ("TryStar", "orelse"): ("try:\n    pass\nexcept* E:\n    pass\nelse:\n    BODY", "eager", "<module>"),
    ("TryStar", "finalbody"): ("try:\n    pass\nexcept* E:\n    pass\nfinally:\n    BODY", "eager", "<module>"),
    ("ExceptHandler", "body"): ("try:\n    pass\nexcept E:\n    BODY", "eager", "<module>"),
    ("match_case", "body"): ("match y:\n    case 1:\n        BODY", "eager", "<module>"),
}


def plant(template: str) -> str:
    marker = re.search(r"^( *)BODY", template, re.M)
    assert marker is not None
    indent = marker.group(1)
    return template.replace("BODY", f"import planted_mod\n{indent}planted_call()")


def test_every_statement_list_in_the_grammar_has_a_template():
    derived = statement_list_fields() - NOT_IN_A_SOURCE_FILE
    assert derived == set(TEMPLATES), (
        f"unhandled grammar: {sorted(derived - set(TEMPLATES))}; stale templates: {sorted(set(TEMPLATES) - derived)}"
    )


@pytest.mark.parametrize("where", sorted(TEMPLATES), ids=lambda w: ".".join(w))
def test_an_import_and_a_call_planted_in_each_statement_list_are_found(where):
    template, kind, scope = TEMPLATES[where]
    source = plant(template)
    planted_in = next(node for node in ast.walk(ast.parse(source)) if type(node).__name__ == where[0])
    assert any(isinstance(s, ast.Import) for s in getattr(planted_in, where[1])), "template plants the wrong field"

    tree = Tree.from_sources({"m.py": source})
    assert [(e.target, e.kind, e.scope) for e in tree.edges(ALL)] == [("planted_mod", kind, scope)]
    assert sites(tree, call_to("planted_call"), rule="g", fix="").found == {f"m::{scope}[planted_call]": 1}


def test_type_checking_body_is_typing_in_every_position():
    tree = Tree.from_sources(
        {"m.py": "def f():\n    if TYPE_CHECKING:\n        import t\n    else:\n        import r\n"}
    )
    assert [(e.target, e.kind) for e in tree.edges(ALL)] == [("t", "typing"), ("r", "lazy")]
