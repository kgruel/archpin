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
        lines = [f"ratchet {self.rule!r}: {status} (examined {self.examined})"]
        for f in self.findings:
            lines += [f"  {f.kind}  {f.key}", f"    at: {f.where}", f"    {f.detail}", f"    fix: {f.fix}"]
        return "\n".join(lines)

    def check(self) -> None:
        """Raise AssertionError with the rendered report when there is any finding."""
        __tracebackhide__ = True
        if self.findings:
            raise AssertionError(self.render())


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
    doors = doors or {}
    where = where or {}
    notes = notes or {}
    findings: list[Finding] = []

    def add(kind: str, key: str, at: str, detail: str, how: str) -> None:
        note = notes.get(key)
        findings.append(Finding(rule, kind, key, at, f"{detail}; {note}" if note else detail, how))

    entries = dict(allow.entries)
    total = 0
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
        total += entry.count
        if entry.count < 1:
            add("DECLARATION", key, allowlist, f"Exempt.count is {entry.count}", "a count is at least 1")
        if not entry.why.strip():
            add(
                "BLANK_WHY",
                key,
                allowlist,
                "the exemption gives no reason",
                "write why this site is legitimate in Exempt(why=...)",
            )
    if allow.pin != total:
        add(
            "PIN",
            f"pin {allow.pin}",
            allowlist,
            f"pin is {allow.pin}, the entries' counts sum to {total}",
            f"set pin={total}: pin is the sum of every Exempt.count, so growth is a second, explicit edit",
        )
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
        if door.count < 1:
            add("DECLARATION", key, "doors", f"Door.count is {door.count}", "a count is at least 1")

    for key in sorted(set(found) | set(entries) | set(doors)):
        n = found.get(key, 0)
        at = where.get(key) or "found population"
        exempt = entries.get(key)
        door = doors.get(key)
        if isinstance(door, Door):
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
        elif isinstance(exempt, Exempt):
            pin_after = allow.pin + n - exempt.count
            if n == 0:
                add(
                    "VANISHED",
                    key,
                    allowlist,
                    f"declared {exempt.count} ({exempt.why.strip() or 'no reason'}), found 0",
                    f"delete the entry and lower pin {allow.pin} -> {pin_after}",
                )
            elif n > exempt.count:
                add(
                    "COUNT_UP",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"{fix}; if every occurrence is legitimate, raise count {exempt.count} -> {n} and pin "
                    f"{allow.pin} -> {pin_after}",
                )
            elif n < exempt.count:
                add(
                    "COUNT_DOWN",
                    key,
                    at,
                    f"declared {exempt.count}, found {n}",
                    f"lower count {exempt.count} -> {n} and pin {allow.pin} -> {pin_after}",
                )
        elif exempt is None and door is None and n:
            declare = "Exempt(why=...)" if n == 1 else f"Exempt(why=..., count={n})"
            add(
                "NEW",
                key,
                at,
                f"found {n}, not declared",
                f"{fix}; if this site is legitimate, declare {declare} and raise pin {allow.pin} -> {allow.pin + n}",
            )
    return findings
