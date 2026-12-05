"""Fail if the owner's real name or PC user name is anywhere in the tree.

Run it before a public snapshot is cut, beside the secret scan (issue #217):

    python docs/check_personal.py                      # the whole repo
    python docs/check_personal.py --exclude snapshots  # skip a folder
    python docs/check_personal.py path/to/copy         # another tree

The words it looks for are stored as SHA-256 hashes, so this file does not hold them.
That only stops a casual reader: a short word's hash can be guessed by trying words.

It reads every file as bytes and looks inside zip files (.pptx, .docx and the like).
It does not open other compressed data, such as a PDF's text streams or a git bundle.
"""
import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
import zipfile

# sha256 of each lower-case word. A word matches anywhere inside a run of letters.
BANNED = frozenset((
    "fe14b2e7e24c780d4c4dfae9fe45b95338605a55eb409ffc01078c749d6180ce",
    "fdb7d5c701a3b4a9981e98fd486d22b51b51f2e91605540e57081d440573c009",
))
RUN = re.compile(rb"[a-z]+")
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}


def _digest(word):
    return hashlib.sha256(word).hexdigest()


def find_hits(data, banned=BANNED, lengths=(5, 7)):
    """Return the 1-based line numbers in `data` (bytes) that hold a banned word."""
    lines = set()
    seen = {}
    # UTF-16 text has a zero byte between letters, so drop those before looking.
    for raw_no, raw in enumerate(data.split(b"\n"), 1):
        low = raw.replace(b"\x00", b"").lower()
        for run in RUN.findall(low):
            for size in lengths:
                for i in range(len(run) - size + 1):
                    piece = run[i:i + size]
                    bad = seen.get(piece)
                    if bad is None:
                        bad = seen[piece] = _digest(piece) in banned
                    if bad:
                        lines.add(raw_no)
    return sorted(lines)


def check_bytes(name, data, banned=BANNED, lengths=(5, 7)):
    problems = [f"{name}:{n}: a banned personal word" for n in find_hits(data, banned, lengths)]
    if zipfile.is_zipfile(io.BytesIO(data)):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for member in z.namelist():
                    if find_hits(z.read(member), banned, lengths):
                        problems.append(f"{name}!{member}: a banned personal word")
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as err:
            problems.append(f"{name}: can't read the zip ({err})")
    return problems


def list_files(root):
    """Tracked files when `root` is a git checkout's top folder, else every file under it."""
    if os.path.isdir(os.path.join(root, ".git")) or os.path.isfile(os.path.join(root, ".git")):
        out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout
        return [p for p in out.decode("utf-8").split("\0") if p]
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            found.append(os.path.relpath(os.path.join(folder, n), root).replace(os.sep, "/"))
    return found


def main(argv, banned=BANNED, lengths=(5, 7)):
    parser = argparse.ArgumentParser(description="Fail if a banned personal word is in the tree.")
    parser.add_argument("root", nargs="?", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--exclude", action="append", default=[], help="a top folder to skip; repeat for more")
    args = parser.parse_args(argv)
    skip = tuple(e.strip("/") + "/" for e in args.exclude)
    problems = []
    count = 0
    for rel in list_files(args.root):
        if skip and rel.startswith(skip):
            continue
        if find_hits(rel.encode("utf-8"), banned, lengths):
            problems.append(f"{rel}: a banned personal word in the file's name")
        path = os.path.join(args.root, rel)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        with open(path, "rb") as handle:
            problems.extend(check_bytes(rel, handle.read(), banned, lengths))
        count += 1
    for p in problems:
        print(p)
    print(f"PERSONAL CHECK {'FAILED' if problems else 'CLEAN'}: {count} files, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
