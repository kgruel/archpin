from archpin import Tree

CEILING = 68_613


def test_source_size_only_moves_down(tree: Tree):
    total = sum(tree.lines(code=True).values())
    assert total <= CEILING, f"src/siftd grew to {total} code lines, past its ceiling of {CEILING}: delete first"
    assert total == CEILING, f"src/siftd shrank to {total} code lines: lower CEILING to {total} in the same change"
