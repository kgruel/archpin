"""A source-size ceiling for src/siftd that only moves down (note 05 §3). siftd has no such test yet.

Counted in physical lines from `Tree.lines()`. It fails when the tree grows past the ceiling, and
when the tree shrinks without the ceiling following it down.
"""

from ratchets import Tree

CEILING = 83_807  # physical lines in src/siftd/**/*.py at 692be278


def test_source_size_only_moves_down(tree: Tree):
    total = sum(tree.lines().values())
    assert total <= CEILING, f"src/siftd grew to {total} lines, past its ceiling of {CEILING}: delete before adding"
    assert total == CEILING, f"src/siftd shrank to {total} lines: lower CEILING to {total} in the same change"
