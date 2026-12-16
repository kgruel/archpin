"""The ledger every rule ends in: a found population held exactly against declared exemptions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

# Report order: what the reader must fix first comes first.
KINDS = (
    "UNPARSABLE",
    "UNRESOLVABLE",
    "DECLARATION",
    "UNGROUPED",
    "CYCLE",
    "NEW",
    "COUNT_UP",
    "COUNT_DOWN",
    "VANISHED",
    "MISSING_DOOR",
    "PIN",
    "BLANK_WHY",
)


@dataclass(frozen=True)
class Exempt:
    """A tolerated site: its exact occurrence count and why. Shrink-only debt."""

    why: str
    count: int = 1
    ref: str | None = None


@dataclass(frozen=True)
class Door:
    """A permanent owner: the place a rule says the property must live. Must be found, at exactly `count`."""

    count: int = 1


@dataclass(frozen=True)
class Allow:
    """Exemptions keyed by site key, plus a pin.

    `pin` must equal the sum of every entry's `count`, so adding an exemption or raising a count
    takes a second, explicit edit. Exactness forces removal: an entry nothing matches fails until
    it is deleted.
    """

    pin: int = 0
    entries: Mapping[str, Exempt] = field(default_factory=dict)

    def check(
        self,
        found: Mapping[str, int],
        *,
        rule: str,
        fix: str,
        doors: Mapping[str, Door] | None = None,
        where: Mapping[str, str] | None = None,
    ) -> Report:
        """Hold any population (code sites, fixtures, rows) against this allowlist and `doors`."""
        population = {key: n for key, n in found.items() if n}
        findings = ledger(population, rule=rule, fix=fix, allow=self, doors=doors, where=where)
        return Report(rule, len(population), tuple(sort_findings(findings)), population)


@dataclass(frozen=True)
class Finding:
    rule: str
    kind: str
    key: str
    where: str
    detail: str
    fix: str


@dataclass(frozen=True)
class Report:
    """One rule's result: what it examined, what it found, and every finding."""

    rule: str
    examined: int
    findings: tuple[Finding, ...]
    found: Mapping[str, int] = field(default_factory=dict)

    def keys(self, kind: str | None = None) -> set[str]:
        return {f.key for f in self.findings if kind is None or f.kind == kind}

    def render(self) -> str:
        count = len(self.findings)
        status = "clean" if not count else f"{count} finding{'s' if count != 1 else ''}"
        lines = [f"archpin {self.rule!r}: {status} (examined {self.examined})"]
        for f in self.findings:
            lines += [f"  {f.kind}  {f.key}", f"    at: {f.where}", f"    {f.detail}", f"    fix: {f.fix}"]
        return "\n".join(lines)

    def check(self) -> None:
        """Raise AssertionError with the rendered report when there is any finding."""
        __tracebackhide__ = True
        if self.findings:
            raise AssertionError(self.render())


def _ill_typed(value: object, kind: type) -> str | None:
    """The type name of `value` when it is not a `kind`. A bool is never an int here: a count of True is a typo."""
    return None if isinstance(value, kind) and not isinstance(value, bool) else type(value).__name__


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (KINDS.index(f.kind), f.key, f.where, f.detail))


def ledger(
    found: Mapping[str, int],
    *,
    rule: str,
    fix: str,
    allow: Allow,
    doors: Mapping[str, Door] | None = None,
    where: Mapping[str, str] | None = None,
    notes: Mapping[str, str] | None = None,
    allowlist: str = "allowlist",
) -> list[Finding]:
    """Findings for `found` against `allow` and `doors`. `notes` adds rule-specific detail per key; `allowlist`
    names `allow` where a finding points at it."""
    if not isinstance(allow.entries, Mapping):  # a field's type is a finding; the container's is an argument error
        raise TypeError(f"{allowlist} entries is {type(allow.entries).__name__}, not a mapping of key to Exempt")
    if doors is not None and not isinstance(doors, Mapping):
        raise TypeError(f"doors is {type(doors).__name__}, not a mapping of key to Door")
    doors = doors or {}
    where = where or {}
    notes = notes or {}
    findings: list[Finding] = []

    def add(kind: str, key: str, at: str, detail: str, how: str) -> None:
        note = notes.get(key)
        findings.append(Finding(rule, kind, key, at, f"{detail}; {note}" if note else detail, how))

    entries = dict(allow.entries)
    counted: dict[str, Exempt] = {}  # the Exempt entries whose count is an int: summed into the pin, held per key
    uncountable = False
    for key, entry in sorted(entries.items()):
        if not isinstance(entry, Exempt):
            add(
                "DECLARATION",
                key,
                allowlist,
                f"entry is {type(entry).__name__}, not Exempt",
                "an Allow holds Exempt entries only; a permanent owner is a Door, passed as doors=",
            )
            continue
        if bad := _ill_typed(entry.why, str):
            add("DECLARATION", key, allowlist, f"Exempt.why is {bad}, not str", "write the reason as text in why=")
        elif not entry.why.strip():
            add(
                "BLANK_WHY",
                key,
                allowlist,
                "the exemption gives no reason",
                "write why this site is legitimate in Exempt(why=...)",
            )
        if bad := _ill_typed(entry.count, int):
            add("DECLARATION", key, allowlist, f"Exempt.count is {bad}, not int", "a count is an int, at least 1")
            uncountable = True
            continue
        counted[key] = entry
        if entry.count < 1:
            add("DECLARATION", key, allowlist, f"Exempt.count is {entry.count}", "a count is at least 1")
    total = sum(entry.count for entry in counted.values())
    pin = allow.pin
    if bad := _ill_typed(allow.pin, int):
        pin = total  # the fixes below compute their pin edits from the sum instead
        add("DECLARATION", "pin", allowlist, f"pin is {bad}, not int", f"set pin={total}: the sum of every count")
    elif allow.pin != total and not uncountable:  # an ill-typed count leaves no sum to hold the pin to
        add(
            "PIN",
            f"pin {allow.pin}",
            allowlist,
            f"pin is {allow.pin}, the entries' counts sum to {total}",
            f"set pin={total}: pin is the sum of every Exempt.count, so growth is a second, explicit edit",
        )
    held: dict[str, Door] = {}  # the doors whose count is an int, held per key
    for key, door in sorted(doors.items()):
        if not isinstance(door, Door):
            add(
                "DECLARATION",
                key,
                "doors",
                f"entry is {type(door).__name__}, not Door",
                "doors= holds Door entries only; debt is an Exempt in an Allow",
            )
            continue
        if key in entries:
            add(
                "DECLARATION",
                key,
                f"{allowlist} and doors",
                "declared both as an Exempt and as a Door",
                "a site is either debt (Exempt) or its permanent owner (Door), not both",
            )
        if bad := _ill_typed(door.count, int):
            add("DECLARATION", key, "doors", f"Door.count is {bad}, not int", "a count is an int, at least 1")
            continue
        held[key] = door
        if door.count < 1:
            add("DECLARATION", key, "doors", f"Door.count is {door.count}", "a count is at least 1")

    for key in sorted(set(found) | set(entries) | set(doors)):
        n = found.get(key, 0)
        at = where.get(key) or "found population"
        exempt = counted.get(key)
        door = held.get(key)
        if door is not None:
            if n == 0:
                add(
                    "MISSING_DOOR",
                    key,
                    "doors",
                    f"the door is declared {door.count}, found 0",
                    "no site matches this door: if the owner moved, point the Door at its new key; if it does not "
                    "exist, create it",
                )
            elif n != door.count:
                add(
                    "COUNT_UP" if n > door.count else "COUNT_DOWN",
                    key,
                    at,
                    f"the door is declared {door.count}, found {n}",
                    f"{fix}; if the owner itself changed, set Door(count={n})",
                )
        elif exempt is not None:
            pin_after = pin + n - exempt.count
            why = exempt.why.strip() if isinstance(exempt.why, str) else ""
            if n == 0:
                add(
                    "VANISHED",
                    key,
                    allowlist,
                    f"declared {exempt.count} ({why or 'no reason'}), found 0",
                    f"delete the entry and lower pin {pin} -> {pin_after}",
                )
            elif n > exempt.count:
                add(
                    "COUNT_UP",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"{fix}; if every occurrence is legitimate, raise count {exempt.count} -> {n} and pin "
                    f"{pin} -> {pin_after}",
                )
            elif n < exempt.count:
                add(
                    "COUNT_DOWN",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"lower count {exempt.count} -> {n} and pin {pin} -> {pin_after}",
                )
        elif key not in entries and key not in doors and n:
            declare = "Exempt(why=...)" if n == 1 else f"Exempt(why=..., count={n})"
            add(
                "NEW",
                key,
                at,
                f"found {n}, not declared",
                f"{fix}; if this site is legitimate, declare {declare} and raise pin {pin} -> {pin + n}",
            )
    return findings
