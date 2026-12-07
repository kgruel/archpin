"""Projecting ratchets keys onto the keys siftd's own helpers produce, so populations can be compared.

siftd's `sites_by_function` keys a site by (path under src/siftd, innermost *function* name): a
class does not rebind the scope, so a method is its bare name and a class-body statement belongs
to whatever encloses the class. ratchets keys by qualname. The projection below is exact in one
direction (qualname -> siftd scope), and siftd's collisions (two classes' `render`) merge counts.
"""

import ast
from collections import Counter
from functools import cache
from pathlib import Path

from ratchets import Hit


def rel(path: str) -> str:
    return path.removeprefix("src/siftd/")


@cache
def _scope_map(source_path: str) -> dict[str, str]:
    """qualname -> siftd scope for every def and class in one file."""
    tree = ast.parse(Path(source_path).read_text())
    out = {"<module>": "<module>"}

    def visit(node: ast.AST, qual: str, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                name = child.name if qual == "<module>" else f"{qual}.{child.name}"
                inner = child.name if not isinstance(child, ast.ClassDef) else function
                out[name] = inner
                visit(child, name, inner)
            else:
                visit(child, qual, function)

    visit(tree, "<module>", "<module>")
    return out


def siftd_scope(root: Path, hit: Hit) -> str:
    return _scope_map(str(root / hit.path))[hit.scope]


def by_function(root: Path, hits: list[Hit]) -> dict[tuple[str, str], dict[str, int]]:
    """`hits` in the shape `sites_by_function` returns: {(path, function): {label: count}}."""
    out: dict[tuple[str, str], Counter[str]] = {}
    for hit in hits:
        out.setdefault((rel(hit.path), siftd_scope(root, hit)), Counter())[hit.label] += 1
    return {key: dict(counts) for key, counts in out.items()}
