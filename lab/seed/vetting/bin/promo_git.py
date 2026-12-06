"""The promotions project's `main` branch, read and written as JSON files (story P1-F5-S1, #142).

`GitBranch` (gitrepo.py) writes only vetting verdicts, records and reports. The promotion job also
writes three other kinds of file, and only to the `supply-chain/promotions` project:
  approved/sha256/<xx>/<hex>.json                    an index entry (promo_index.entry_path)
  refused/sha256/<xx>/<hex>/<drop>.<path-hash>.json  a refusal (promo_index.refusal_path)
  removed/sha256/<xx>/<hex>.json                     the record of a purge (promo_index.removal_path)
This subclass accepts exactly those three shapes and nothing else, so a bug in the job cannot write
a stray file into the index. Clone, commit, push and token handling are the parent's.
The vetting job must never import this module. Python 3.12, standard library only.
"""
import json
import os
import re
from pathlib import Path

from gitrepo import GitBranch, GitError

_DROP = r"drop-[0-9]{8}-[0-9]+(-(oci|rpm|raw|feed|ocp))?"
_ENTRY = re.compile(r"approved/sha256/(?P<xx>[0-9a-f]{2})/(?P<hex>[0-9a-f]{64})\.json")
_REFUSAL = re.compile(r"refused/sha256/(?P<xx>[0-9a-f]{2})/(?P<hex>[0-9a-f]{64})/%s\.[0-9a-f]{16}\.json" % _DROP)
_REMOVAL = re.compile(r"removed/sha256/(?P<xx>[0-9a-f]{2})/(?P<hex>[0-9a-f]{64})\.json")
AUTHOR = ("promotion-bot", "promotion-bot@vet-git01")


def _safe(rel):
    if not isinstance(rel, str):
        return False
    m = _ENTRY.fullmatch(rel) or _REFUSAL.fullmatch(rel) or _REMOVAL.fullmatch(rel)
    return bool(m) and m["hex"][:2] == m["xx"]


class IndexBranch(GitBranch):
    def __init__(self, workdir, remote_url, user, token, cafile, branch="main", author=AUTHOR, git="git"):
        super().__init__(workdir, remote_url, user, token, cafile, branch, author=author, git=git)

    def read_json(self, rel):
        """The parsed file, or None when it is absent. Text that is not JSON raises GitError."""
        if not _safe(rel):
            raise ValueError("unsafe index path: %r" % (rel,))
        text = self.read_text(rel)
        if text is None:
            return None
        try:
            return json.loads(text)
        except ValueError:
            raise GitError("index file %s is not valid JSON" % rel)

    def write_json(self, rel, obj):
        """Write one entry, refusal or removal record in the clone. Commit it with `commit_push`."""
        if not _safe(rel):
            raise ValueError("unsafe index path: %r" % (rel,))
        path = Path(self.workdir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # A temp file and a rename, so a failed write never leaves a partial file for `git add -A`.
        tmp = path.with_name(path.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(obj, sort_keys=True, indent=2) + "\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return str(path)
