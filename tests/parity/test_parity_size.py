"""The size ceiling's population is siftd's own enumeration of its sources.

siftd has no file-size test to compare verdicts with, so "caught by both" cannot apply: the
original side here is `support.source_files()`, the one place siftd's architecture tests enumerate the tree.
"""

import pytest
import test_port_size as port
from conftest import load_tree, originals


def test_the_files_and_their_line_counts_are_siftds(siftd_root, tree):
    support = originals(siftd_root, "support")["support"]
    theirs = {p.relative_to(siftd_root).as_posix(): p.read_text().count("\n") for p in support.source_files()}
    assert tree.lines() == theirs  # every siftd source ends in a newline, so physical lines = newlines


def test_code_lines_are_at_most_physical_lines_in_every_file(tree):
    physical, code = tree.lines(), tree.lines(code=True)
    assert physical.keys() == code.keys() and all(code[p] <= physical[p] for p in physical)


def test_comments_and_blank_lines_are_free_and_code_is_not(planted):
    port.test_source_size_only_moves_down(load_tree(planted({"src/siftd/api/stats.py": "\n# note\n" * 10})))
    grown = planted({"src/siftd/api/stats.py": "x = 1\n" * 10})
    with pytest.raises(AssertionError, match="past its ceiling"):
        port.test_source_size_only_moves_down(load_tree(grown))
    shrunk = planted({})
    (shrunk / "src" / "siftd" / "math.py").unlink()
    with pytest.raises(AssertionError, match="lower CEILING"):
        port.test_source_size_only_moves_down(load_tree(shrunk))
