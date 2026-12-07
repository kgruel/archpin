"""Ports of two single-door rules: test_vector_decoding.py and test_readonly_opens.py (siftd 692be278).

Vectors are decoded in one place: the loader and the sidecar that mirrors it. Every read-only
open routes through `storage.sqlite.connect_read_only`, counted per marker so a listed site cannot
quietly gain the other URI flag. Both populations are permanent owners (doors), not debt.
"""

import ast

from ratchets import Door, Scope, Tree, call_to, literal_text, sites

DECODERS = {
    "siftd.storage.embeddings::_EmbeddingCache._load_locked[frombuffer]": Door(),
    "siftd.storage.embeddings::_decode_embedding_numpy[frombuffer]": Door(),
    "siftd.storage.vector_sidecar::_write_vectors[frombuffer]": Door(),
    "siftd.storage.vector_sidecar::_vectors_in_rowid_order[frombuffer]": Door(),
}


def test_the_vectors_are_decoded_only_by_the_loader_and_the_sidecar(tree: Tree):
    sites(
        tree,
        call_to("frombuffer"),
        rule="one vector decoder",
        doors=DECODERS,
        fix="read vectors through storage.embeddings.conversation_vectors or the search snapshot",
    ).check()


MARKERS = ("mode=ro", "immutable=1")
READ_ONLY_OPENS = {
    # The owner: the plain open, and the immutable fallback taken only when the medium is unwritable.
    "siftd.storage.sqlite::connect_read_only[mode=ro]": Door(),
    "siftd.storage.sqlite::connect_read_only[immutable=1]": Door(),
    # Permanent carve-out: the drop-in adapter SDK opens other tools' databases and never reaches
    # into storage (adapters/README.md). The same carve-out is in test_imports.py.
    "siftd.adapters.sdk::open_external_db[mode=ro]": Door(),
}


def read_only_uri(node: ast.AST, scope: Scope) -> list[str] | None:
    """One label per marker in a string or f-string literal, so each marker is counted on its own."""
    text = None if scope.is_docstring(node) else literal_text(node)
    if not text:
        return None
    return [marker for marker in MARKERS if marker in text] or None


def test_every_read_only_open_routes_through_connect_read_only(tree: Tree):
    sites(
        tree,
        read_only_uri,
        rule="read-only opens",
        doors=READ_ONLY_OPENS,
        fix="call storage.sqlite.connect_read_only(path), which derives immutability from the medium",
    ).check()
