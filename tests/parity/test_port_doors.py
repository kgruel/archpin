import ast

from archpin import Door, Scope, Tree, call_to, literal_text, sites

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
    "siftd.storage.sqlite::connect_read_only[mode=ro]": Door(),
    "siftd.storage.sqlite::connect_read_only[immutable=1]": Door(),
    "siftd.adapters.sdk::open_external_db[mode=ro]": Door(),
}


def read_only_uri(node: ast.AST, scope: Scope) -> list[str] | None:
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
