"""One check's result, and how a drop's checks combine into a verdict (story P1-F4-S1).

Three results: `passed` (the check ran and passed), `failed` (it ran and failed) and
`not-checkable` (a pin or evidence is missing; always with a code). A `not-checkable` item
must never look like `passed`, so it beats `passed` when checks are combined.
Python 3.12, standard library only.
"""
from dataclasses import dataclass

PASSED, FAILED, NOT_CHECKABLE = "passed", "failed", "not-checkable"


@dataclass
class Check:
    name: str
    result: str  # "passed", "failed" or "not-checkable"
    code: str | None
    detail: str
    # For a `catalog-match` check that passed: the catalog fact it found (story P1-F4-S3).
    # It goes into the item as `catalog_match`, not into the check's own JSON.
    match: dict | None = None
    # For a `malware-scan` check that passed with known false positives (story P1-F1-S9): a list of
    # {signature, file, reason}. It is in the JSON only when it is not empty, so an ordinary check
    # keeps its four keys.
    waived: list | None = None

    def to_json(self):
        out = {"name": self.name, "result": self.result, "code": self.code, "detail": self.detail}
        if self.waived:
            out["waived"] = [dict(w) for w in self.waived]
        return out


def combine(checks):
    """-> (verdict, code). The code is the first one of the kind that decided the verdict."""
    for result, verdict in ((FAILED, "rejected"), (NOT_CHECKABLE, "not-checkable")):
        for c in checks:
            if c.result == result:
                return verdict, c.code
    if any(c.result == PASSED for c in checks):
        return "passed", None
    return "not-checkable", "NO_CHECK"
