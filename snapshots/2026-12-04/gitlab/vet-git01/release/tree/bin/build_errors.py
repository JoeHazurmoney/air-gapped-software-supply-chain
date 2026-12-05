"""The ways a bundle build can fail, one name each (story P1-F6-S2).

A build step raises `BuildError(code, msg)`. The job prints the code, so a person reading the log knows
the cause at once. The list is closed: a code that is not here is a mistake in the caller, and
`BuildError` raises ValueError. There is no code for modules, because modules are copied unchanged.
`msg` is plain words. It never holds a password or a token.
"""

CODES = (
    "BUSY_WINDOW",
    "NO_MEMORY",
    "NO_DISK",
    "NOT_MERGED",
    "LOCK_STORE_MISMATCH",
    "RECORD_MISMATCH",
    "CLOSURE_FAILED",
    "REPO_UNREADABLE",
    "OCP_BUILDER_FAILED",
)


class BuildError(Exception):
    def __init__(self, code, msg):
        if code not in CODES:
            raise ValueError("unknown build error code %r" % (code,))
        super().__init__("%s: %s" % (code, msg))
        self.code = code
        self.msg = msg
