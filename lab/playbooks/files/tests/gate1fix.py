"""Test helper: build a copy of the Gate 1 facts folder that a test may change freely.

The fixture lives in fixtures/gate1/. Windows limits a path to 260 characters, and the facts layout
has paths of 190 or more, so each fixture file has a short flat name in `facts/`, and `layout.json`
maps that name to its path in the facts folder. `build()` copies each file to its full path.
Lock and system manifest versions are stored once, in `blobs/`, and `history.json` says which
commit holds which.
`build()` puts each one at gitlab/manifests/at/<commit>/, with a `.status` file beside it, as the
playbook saves them. A test then edits the copy, never the fixture.
"""
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "gate1")


def _layout():
    with open(os.path.join(FIX, "layout.json"), "r", encoding="utf-8") as f:
        return json.load(f)


LAYOUT = _layout()
BY_PATH = dict((rel, name) for name, rel in LAYOUT.items())


def _read(rel):
    """Read one fixture by its path in the facts folder."""
    with open(os.path.join(FIX, "facts", BY_PATH[rel]), "r", encoding="utf-8") as f:
        return f.read()


def _bundles():
    return sorted(rel.split("/")[-1][:-5] for rel in LAYOUT.values() if rel.startswith("import01/imported/"))


# Read from the fixture files so a test never types a digest.
B3, B4 = _bundles()
F = _read("pilot01/candidates/%s/sha256.txt" % B3).split()[0]
D = _read("pilot02/skopeo-digest.txt").split()[0]
C3 = json.loads(_read("gitlab/release/builds/%s.json" % B3))["lock_commit"]
C4 = json.loads(_read("gitlab/release/builds/%s.json" % B4))["lock_commit"]
INSTALLTIME = int(_read("pilot01/pkg.txt").split("|")[2])


def _copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)


def build(tmp, bootc=True):
    """Make a full facts folder under `tmp` and return its path."""
    root = os.path.join(tmp, "facts")
    for name, rel in LAYOUT.items():
        _copy(os.path.join(FIX, "facts", name), os.path.join(root, rel))
    with open(os.path.join(FIX, "history.json"), "r", encoding="utf-8") as f:
        history = json.load(f)
    for sha, files in history.items():
        for name, blob in files.items():
            dst = os.path.join(root, "gitlab", "manifests", "at", sha, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if blob is None:
                # A 404 has an empty body and a status file that says so.
                open(dst, "w").close()
                status = "404"
            else:
                shutil.copyfile(os.path.join(FIX, blob), dst)
                status = "200"
            with open(dst + ".status", "w") as f:
                f.write(status + "\n")
    with open(os.path.join(FIX, "copies.json"), "r", encoding="utf-8") as f:
        copies = json.load(f)
    for rel, blob in copies.items():
        _copy(os.path.join(FIX, blob), os.path.join(root, rel))
    if not bootc:
        meta = os.path.join(root, "meta.json")
        with open(meta, "r", encoding="utf-8") as f:
            doc = json.load(f)
        doc["bootc"] = False
        with open(meta, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        shutil.rmtree(os.path.join(root, "pilot02"))
    return root


def edit(root, rel, old, new):
    """Replace `old` with `new` once in a facts file. The test fails if `old` is not there."""
    p = os.path.join(root, rel)
    with open(p, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    assert text.count(old) == 1, "%r occurs %d times in %s, not once" % (old, text.count(old), rel)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(old, new, 1))


def drop(root, rel):
    os.remove(os.path.join(root, rel))


def flip(h):
    """The same hash with its last character changed, for one-character tests."""
    return h[:-1] + ("0" if h[-1] != "0" else "1")
