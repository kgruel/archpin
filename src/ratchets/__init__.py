"""ratchets: architecture ratchets for pytest.

Parse a package once (`Tree`), find where a property occurs (by import edge or by matcher), and
hold that population against an exact, reasoned allowlist that only shrinks (`Allow`). Stdlib
only; it never imports pytest or the code it reads. `Report.check()` raises AssertionError.

"ratchets" is a working name, not a settled one.
"""

from ._ledger import Allow, Door, Exempt, Finding, Report
from ._match import COMPUTED_IMPORT, Matcher, call_to, literal, ref_to
from ._rules import imports, layers, sites
from ._tree import ALL, RUNTIME, Edge, Hit, Kind, Scope, Tree, literal_text

__all__ = [
    "ALL",
    "COMPUTED_IMPORT",
    "RUNTIME",
    "Allow",
    "Door",
    "Edge",
    "Exempt",
    "Finding",
    "Hit",
    "Kind",
    "Matcher",
    "Report",
    "Scope",
    "Tree",
    "call_to",
    "imports",
    "layers",
    "literal",
    "literal_text",
    "ref_to",
    "sites",
]
