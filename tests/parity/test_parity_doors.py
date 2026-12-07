"""The single-door rules against their ports: same sites and counts, same verdicts on plants."""

import pytest
import test_port_doors as port
from conftest import load_tree, originals
from siftd_keys import by_function

from ratchets import call_to

CAUGHT = (AssertionError, pytest.fail.Exception)


def test_decoder_population_is_siftds(siftd_root, tree):
    mod = originals(siftd_root, "support")["support"]
    theirs = mod.sites_by_function(mod.call_to(("frombuffer",)))
    assert by_function(siftd_root, tree.hits(call_to("frombuffer"))) == theirs
    # Approved difference: siftd keys `_EmbeddingCache._load_locked` as bare `_load_locked`.
    assert ("storage/embeddings.py", "_load_locked") in theirs


def test_read_only_population_is_siftds(siftd_root, tree):
    mod = originals(siftd_root, "test_readonly_opens")["test_readonly_opens"]
    ours = {}
    for (path, scope), labels in by_function(siftd_root, tree.hits(port.read_only_uri)).items():
        for marker, count in labels.items():
            ours[(path, scope, marker)] = count
    assert ours == dict(mod._sites())


def test_a_second_decoder_fails_both(planted):
    copy = planted(
        {"src/siftd/api/search.py": "def _planted(blob):\n    import numpy\n    return numpy.frombuffer(blob)"}
    )
    mod = originals(copy, "test_vector_decoding")["test_vector_decoding"]
    with pytest.raises(CAUGHT):
        mod.test_the_vectors_are_decoded_only_by_the_loader_and_the_sidecar()
    with pytest.raises(AssertionError):
        port.test_the_vectors_are_decoded_only_by_the_loader_and_the_sidecar(load_tree(copy))


def test_a_vanished_decoder_fails_both(planted):
    copy = planted(
        {
            "src/siftd/storage/vector_sidecar.py": (
                'matrix = np.frombuffer(b"".join(',
                'matrix = np.fromstring(b"".join(',
            )
        }
    )
    mod = originals(copy, "test_vector_decoding")["test_vector_decoding"]
    with pytest.raises(CAUGHT):
        mod.test_the_vectors_are_decoded_only_by_the_loader_and_the_sidecar()
    with pytest.raises(AssertionError, match="MISSING_DOOR"):
        port.test_the_vectors_are_decoded_only_by_the_loader_and_the_sidecar(load_tree(copy))


def test_a_hand_rolled_read_only_uri_fails_both(planted):
    copy = planted({"src/siftd/api/stats.py": "def _planted(p):\n    return f'file:{p}?mode=ro&immutable=1'"})
    mod = originals(copy, "test_readonly_opens")["test_readonly_opens"]
    with pytest.raises(CAUGHT):
        mod.test_no_unlisted_read_only_uris()
    with pytest.raises(AssertionError) as info:
        port.test_every_read_only_open_routes_through_connect_read_only(load_tree(copy))
    assert "siftd.api.stats::_planted[mode=ro]" in str(info.value)
    assert "siftd.api.stats::_planted[immutable=1]" in str(info.value)


def test_the_owner_gaining_the_other_flag_fails_both(planted):
    copy = planted({"src/siftd/adapters/sdk.py": ("?mode=ro", "?mode=ro&immutable=1")})
    mod = originals(copy, "test_readonly_opens")["test_readonly_opens"]
    with pytest.raises(CAUGHT):
        mod.test_no_unlisted_read_only_uris()
    with pytest.raises(AssertionError, match=r"siftd.adapters.sdk::open_external_db\[immutable=1\]"):
        port.test_every_read_only_open_routes_through_connect_read_only(load_tree(copy))
