"""A source-size ceiling for src/siftd that only moves down. siftd has no such test yet.

Note 05 §3 asks for "a size ceiling counted in code lines that must be lowered whenever the tree
shrinks". Code lines are `Tree.lines(code=True)`: blank and comment-only lines do not count, and
docstrings do. The test fails when the tree grows past the ceiling, and also when the tree shrinks
without the ceiling following it down.
"""

from ratchets import Tree

CEILING = 68_613  # code lines in src/siftd/**/*.py at 692be278 (83,807 physical)


def test_source_size_only_moves_down(tree: Tree):
    total = sum(tree.lines(code=True).values())
    assert total <= CEILING, f"src/siftd grew to {total} code lines, past its ceiling of {CEILING}: delete first"
    assert total == CEILING, f"src/siftd shrank to {total} code lines: lower CEILING to {total} in the same change"
