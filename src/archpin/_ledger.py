from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

KINDS_BY_PRIORITY = (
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
    """A permanent owner: the place a rule says the property must live, and why. Must be found, at exactly `count`."""

    why: str
    count: int = 1
    ref: str | None = None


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


def _wrong_type_name(value: object, kind: type) -> str | None:
    return None if isinstance(value, kind) and not isinstance(value, bool) else type(value).__name__


def _require_mappings(entries: object, doors: object, allowlist_name: str) -> None:
    if not isinstance(entries, Mapping):
        raise TypeError(f"{allowlist_name} entries is {type(entries).__name__}, not a mapping of key to Exempt")
    if doors is not None and not isinstance(doors, Mapping):
        raise TypeError(f"doors is {type(doors).__name__}, not a mapping of key to Door")


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (KINDS_BY_PRIORITY.index(f.kind), f.key, f.where, f.detail))


def ledger(
    found: Mapping[str, int],
    *,
    rule: str,
    fix: str,
    allow: Allow,
    doors: Mapping[str, Door] | None = None,
    where: Mapping[str, str] | None = None,
    notes: Mapping[str, str] | None = None,
    allowlist_name: str = "allowlist",
) -> list[Finding]:
    _require_mappings(allow.entries, doors, allowlist_name)
    doors = doors or {}
    where = where or {}
    notes = notes or {}
    findings: list[Finding] = []

    def add(kind: str, key: str, at: str, detail: str, how: str) -> None:
        note = notes.get(key)
        findings.append(Finding(rule, kind, key, at, f"{detail}; {note}" if note else detail, how))

    entries = dict(allow.entries)
    countable_exempts: dict[str, Exempt] = {}
    total_is_partial = False
    for key, entry in sorted(entries.items()):
        if not isinstance(entry, Exempt):
            add(
                "DECLARATION",
                key,
                allowlist_name,
                f"entry is {type(entry).__name__}, not Exempt",
                "an Allow holds Exempt entries only; a permanent owner is a Door, passed as doors=",
            )
            continue
        if bad := _wrong_type_name(entry.why, str):
            add("DECLARATION", key, allowlist_name, f"Exempt.why is {bad}, not str", "write the reason as text in why=")
        elif not entry.why.strip():
            add(
                "BLANK_WHY",
                key,
                allowlist_name,
                "the exemption gives no reason",
                "write why this site is legitimate in Exempt(why=...)",
            )
        if bad := _wrong_type_name(entry.count, int):
            add("DECLARATION", key, allowlist_name, f"Exempt.count is {bad}, not int", "a count is an int, at least 1")
            total_is_partial = True
            continue
        countable_exempts[key] = entry
        if entry.count < 1:
            add("DECLARATION", key, allowlist_name, f"Exempt.count is {entry.count}", "a count is at least 1")
    total = sum(entry.count for entry in countable_exempts.values())
    pin_for_fixes = allow.pin
    if bad := _wrong_type_name(allow.pin, int):
        pin_for_fixes = total
        add("DECLARATION", "pin", allowlist_name, f"pin is {bad}, not int", f"set pin={total}: the sum of every count")
    elif allow.pin != total and not total_is_partial:
        add(
            "PIN",
            f"pin {allow.pin}",
            allowlist_name,
            f"pin is {allow.pin}, the entries' counts sum to {total}",
            f"set pin={total}: pin is the sum of every Exempt.count, so growth is a second, explicit edit",
        )
    countable_doors: dict[str, Door] = {}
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
                f"{allowlist_name} and doors",
                "declared both as an Exempt and as a Door",
                "a site is either debt (Exempt) or its permanent owner (Door), not both",
            )
        if bad := _wrong_type_name(door.why, str):
            add("DECLARATION", key, "doors", f"Door.why is {bad}, not str", "write the reason as text in why=")
        elif not door.why.strip():
            add(
                "BLANK_WHY",
                key,
                "doors",
                "the door gives no reason",
                "write why this site is the permanent owner in Door(why=...)",
            )
        if bad := _wrong_type_name(door.count, int):
            add("DECLARATION", key, "doors", f"Door.count is {bad}, not int", "a count is an int, at least 1")
            continue
        countable_doors[key] = door
        if door.count < 1:
            add("DECLARATION", key, "doors", f"Door.count is {door.count}", "a count is at least 1")

    for key in sorted(set(found) | set(entries) | set(doors)):
        n = found.get(key, 0)
        at = where.get(key) or "found population"
        exempt = countable_exempts.get(key)
        door = countable_doors.get(key)
        if door is not None:
            if n == 0:
                why = door.why.strip() if isinstance(door.why, str) else ""
                add(
                    "MISSING_DOOR",
                    key,
                    "doors",
                    f"the door is declared {door.count} ({why or 'no reason'}), found 0",
                    "no site matches this door: if the owner moved, point the Door at its new key; if it does not "
                    "exist, create it",
                )
            elif n != door.count:
                add(
                    "COUNT_UP" if n > door.count else "COUNT_DOWN",
                    key,
                    at,
                    f"the door is declared {door.count}, found {n}",
                    f"{fix}; if the owner itself changed, set count {door.count} -> {n}",
                )
        elif exempt is not None:
            pin_after = pin_for_fixes + n - exempt.count
            why = exempt.why.strip() if isinstance(exempt.why, str) else ""
            if n == 0:
                add(
                    "VANISHED",
                    key,
                    allowlist_name,
                    f"declared {exempt.count} ({why or 'no reason'}), found 0",
                    f"delete the entry and lower pin {pin_for_fixes} -> {pin_after}",
                )
            elif n > exempt.count:
                add(
                    "COUNT_UP",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"{fix}; if every occurrence is legitimate, raise count {exempt.count} -> {n} and pin "
                    f"{pin_for_fixes} -> {pin_after}",
                )
            elif n < exempt.count:
                add(
                    "COUNT_DOWN",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"lower count {exempt.count} -> {n} and pin {pin_for_fixes} -> {pin_after}",
                )
        elif key not in entries and key not in doors and n:
            declare = "Exempt(why=...)" if n == 1 else f"Exempt(why=..., count={n})"
            add(
                "NEW",
                key,
                at,
                f"found {n}, not declared",
                f"{fix}; if this site is legitimate, declare {declare} and raise pin {pin_for_fixes} -> {pin_for_fixes + n}",
            )
    return findings
