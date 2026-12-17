"""The doc checks only archpin needs. The family's shared checks are in tests/test_docs.py."""

from __future__ import annotations

import pkgutil

import archpin


def test_the_package_has_no_public_submodule() -> None:
    """docs/api.md documents ``archpin`` alone, so a public submodule would be public surface that
    tests/test_docs.py never compares against a heading."""
    assert [m.name for m in pkgutil.iter_modules(archpin.__path__) if not m.name.startswith("_")] == []
