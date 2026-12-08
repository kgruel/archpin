"""Invariant 2, the ledger matrix, and review fix 5 (doors apart from debt; pin is the sum of counts)."""

import pytest

import ratchets
from ratchets import Allow, Door, Exempt, Tree, imports, layers, sites


# Each rule exposes one key whose occurrence count the scenario controls.
def run_allow_check(n, allow, doors):
    return Allow.check(allow, {"k": n} if n else {}, rule="r", fix="fix it", doors=doors)


def run_sites(n, allow, doors):
    tree = Tree.from_sources({"m.py": "go()\n" * n})
    return sites(
        tree,
        lambda node, scope: "go" if type(node).__name__ == "Call" else None,
        rule="r",
        fix="fix it",
        allow=allow,
        doors=doors,
    )


def run_imports(n, allow, doors):
    assert doors is None and n <= 1
    tree = Tree.from_sources({"m.py": "import bad\n" * n})
    return imports(tree, rule="r", within=["m"], forbid=["bad"], fix="fix it", allow=allow)


def run_layers(n, allow, doors):
    assert doors is None and n <= 1
    tree = Tree.from_sources({"p/__init__.py": "", "p/low.py": "from . import high\n" * n, "p/high.py": ""})
    return layers(
        tree, rule="r", groups={"low": ["p.low"], "high": ["p", "p.high"]}, may_import={"high": ["low"]}, allow=allow
    )


KEY = {
    run_allow_check: "k",
    run_sites: "m::<module>[go]",
    run_imports: "m -> bad",
    run_layers: "p.low -> p.high",
}

# state -> (found count, entries for the key, pin, doors-or-None, expected finding kind or None)
STATES = {
    "clean": (1, Exempt("legit"), 1, None, None),
    "new": (1, None, 0, None, "NEW"),
    "vanished": (0, Exempt("legit"), 1, None, "VANISHED"),
    "count up": (2, Exempt("legit"), 1, None, "COUNT_UP"),
    "count down": (1, Exempt("legit", count=2), 2, None, "COUNT_DOWN"),
    "pin mismatch": (1, Exempt("legit"), 2, None, "PIN"),
    "blank why": (1, Exempt("  "), 1, None, "BLANK_WHY"),
    "missing door": (0, None, 0, Door(), "MISSING_DOOR"),
    "door clean": (1, None, 0, Door(), None),
    "door count up": (2, None, 0, Door(), "COUNT_UP"),
    "door count down": (1, None, 0, Door(count=2), "COUNT_DOWN"),
}

# An import edge counts once per (source, target), so no edge key can be found twice; and only
# `sites()` and `Allow.check` have permanent doors.
NOT_APPLICABLE = {
    (run_imports, "count up"),
    (run_layers, "count up"),
    *((rule, state) for rule in (run_imports, run_layers) for state in STATES if state.startswith(("door", "missing"))),
}


@pytest.mark.parametrize("state", sorted(STATES))
@pytest.mark.parametrize("rule", list(KEY), ids=lambda r: r.__name__)
def test_every_rule_and_state_yields_exactly_one_finding_of_its_kind(rule, state):
    if (rule, state) in NOT_APPLICABLE:
        pytest.skip("not reachable for this rule")
    n, entry, pin, door, expected = STATES[state]
    key = KEY[rule]
    allow = Allow(pin=pin, entries={key: entry} if entry else {})
    report = rule(n, allow, {key: door} if door else None)
    kinds = [f.kind for f in report.findings]
    assert kinds == ([expected] if expected else []), report.render()


def test_raising_an_exempt_count_trips_the_pin():
    """Pinning the entry count (the design) let `count=1` -> `count=2` pass silently."""
    tree = Tree.from_sources({"m.py": "go()\ngo()\n"})
    grown = Allow(pin=1, entries={"m::<module>[go]": Exempt("legit", count=2)})
    report = sites(
        tree, lambda node, scope: "go" if type(node).__name__ == "Call" else None, rule="r", fix="", allow=grown
    )
    assert [f.kind for f in report.findings] == ["PIN"]
    assert "set pin=2" in report.findings[0].fix


def test_doors_are_not_debt_and_do_not_count_toward_the_pin():
    tree = Tree.from_sources({"m.py": "def owner():\n    go()\ndef other():\n    go()\n"})
    report = sites(
        tree,
        lambda node, scope: "go" if type(node).__name__ == "Call" else None,
        rule="r",
        fix="",
        doors={"m::owner[go]": Door()},
        allow=Allow(pin=1, entries={"m::other[go]": Exempt("tolerated")}),
    )
    assert report.findings == ()


def test_an_allow_holds_exemptions_only():
    report = Allow(pin=0, entries={"k": Door()}).check({"k": 1}, rule="r", fix="")  # type: ignore[dict-item]
    assert [f.kind for f in report.findings] == ["DECLARATION"]


def test_doors_hold_doors_only():
    """An Exempt passed as a door would skip the pin and the blank-why check."""
    report = Allow().check({"k": 1}, rule="r", fix="", doors={"k": Exempt("", count=1)})  # type: ignore[dict-item]
    assert [(f.kind, f.key) for f in report.findings] == [("DECLARATION", "k")], report.render()


def test_the_two_allowlists_of_a_rule_are_told_apart():
    """layers() and imports() hold edges against allow= and computed imports against unresolved=."""
    tree = Tree.from_sources({"m.py": "import importlib\ndef f(n):\n    importlib.import_module(n)\n"})
    report = layers(tree, rule="r", groups={"m": ["m"]}, may_import={}, allow=Allow(pin=1), unresolved=Allow(pin=1))
    assert sorted((f.kind, f.where) for f in report.findings if f.kind == "PIN") == [
        ("PIN", "allowlist"),
        ("PIN", "unresolved allowlist"),
    ]


def test_a_key_cannot_be_both_debt_and_a_door():
    report = Allow(pin=1, entries={"k": Exempt("x")}).check({"k": 1}, rule="r", fix="", doors={"k": Door()})
    assert [f.kind for f in report.findings] == ["DECLARATION"]


def test_a_count_below_one_is_a_declaration_error():
    zero = Allow(pin=0, entries={"k": Exempt("legit", count=0)}).check({}, rule="r", fix="")
    assert zero.keys("DECLARATION") == {"k"}, zero.render()
    door = Allow().check({"d": 1}, rule="r", fix="", doors={"d": Door(count=0)})
    assert door.keys("DECLARATION") == {"d"}, door.render()


def test_cap_and_file_lines_are_not_part_of_the_kit():
    assert not hasattr(ratchets, "Cap") and not hasattr(ratchets, "file_lines")


def test_allow_check_takes_populations_that_are_not_code():
    golden = {"fixture-a.jsonl": 3, "fixture-b.jsonl": 0}
    report = Allow(pin=3, entries={"fixture-a.jsonl": Exempt("dedup keeps three", count=3)}).check(
        golden, rule="golden dedup", fix="dedupe the fixture"
    )
    assert report.findings == () and report.found == {"fixture-a.jsonl": 3}
    report.check()


def test_report_check_raises_the_rendered_report():
    report = Allow().check({"k": 1}, rule="r", fix="do the thing")
    with pytest.raises(AssertionError) as info:
        report.check()
    assert str(info.value) == report.render()
    assert report.render().splitlines()[:2] == ["ratchet 'r': 1 finding (examined 1)", "  NEW  k"]
