"""Copy design specs and plans into the Obsidian vault, and list them in its index note.

Every story copies its design spec and plan to the vault (Joe, 2026-11-26).
The originals here change or vanish as branches merge, so the vault keeps the record.

Usage: python docs/superpowers/sync_to_vault.py [--vault DIR] [--dry-run] [files...]
With no files, syncs every spec and plan in this checkout. Run it from the story's
checkout once the files are committed, and again after the PR merges. Fetch first:
"on main" is judged against your copy of origin/main. Standard library only.
"""
import argparse
import collections
import datetime
import os
import re
import subprocess
import sys

FOLDER = "architecture-software-supply-chain/plan/implementation-plans"
INDEX = "Implementation plans.md"
SECTION = "## Story designs and plans"
DEFAULT_VAULT = os.path.join(os.path.expanduser("~"), "OneDrive", "Documents", "obsidian")
# Repo folder -> (vault subfolder, note type, words for the description).
KINDS = {
    "docs/superpowers/specs/": ("design-specs", "Design", "design spec"),
    "docs/superpowers/plans/": ("story-plans", "Plan", "story plan"),
}
SUFFIX = re.compile(r"[\s:]*(\((short )?design\)|design|Implementation Plan)$", re.I)
CELL_SPLIT = re.compile(r"(?<!\\)\|")

Result = collections.namedtuple("Result", "relpath status target label found kind")


class SyncError(Exception):
    pass


def label(title):
    """The story's name from a spec or plan title, without "(design)" or "Implementation Plan"."""
    return SUFFIX.sub("", title.strip()).rstrip(" :-")


def git(repo, *args, check=True):
    proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if check and proc.returncode:
        raise SyncError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def kind_of(relpath):
    for prefix, kind in KINDS.items():
        if relpath.startswith(prefix) and relpath.endswith(".md") and "/" not in relpath[len(prefix):]:
            return kind
    raise SyncError(f"{relpath}: not a spec or plan (expected docs/superpowers/specs/ or plans/*.md)")


def found_for(repo, relpath):
    """'on main' when origin/main holds the same content, else the current branch."""
    main = git(repo, "rev-parse", "-q", "--verify", f"origin/main:{relpath}", check=False)
    if main and main == git(repo, "rev-parse", f"HEAD:{relpath}"):
        return "on main"
    branch = git(repo, "branch", "--show-current") or "detached " + git(repo, "rev-parse", "--short", "HEAD")
    return f"branch {branch}"


def render(relpath, kind, body, sha, date, found, now):
    sub, typ, words = kind
    title = next((ln[2:] for ln in body.splitlines() if ln.startswith("# ")), os.path.basename(relpath))
    lines = [
        "---",
        f"type: {typ}",
        f"description: {quote(f'{label(title)}: {words} ({found}).')}",
        "tags: [architecture-software-supply-chain, plan, implementation-plan]",
        "projects: [architecture-software-supply-chain]",
        "status: archived",
        f"source: {quote(f'{relpath} @ {sha}')}",
        f"source_date: {date}",
        f"found: {quote(found)}",
        f"generated: {{by: sync_to_vault.py, at: {now}}}",
        "---",
        "",
    ]
    return "\n".join(lines) + body, label(title)


def without_generated(text):
    return "\n".join(ln for ln in text.split("\n") if not ln.startswith("generated: "))


def prepare(repo, relpath, now):
    """Work out one file's copy. Raises SyncError before anything is written."""
    kind = kind_of(relpath)
    if not os.path.isfile(os.path.join(repo, relpath)):
        raise SyncError(f"{relpath}: no such file")
    if git(repo, "status", "--porcelain", "--", relpath):
        raise SyncError(f"{relpath}: not committed; commit it first so the copy matches a commit")
    sha, date = git(repo, "log", "-1", "--format=%h %cs", "--", relpath).split()
    body = git(repo, "show", f"HEAD:{relpath}") + "\n"
    found = found_for(repo, relpath)
    text, name = render(relpath, kind, body.replace("\r\n", "\n"), sha, date, found, now)
    target = f"{FOLDER}/{kind[0]}/{os.path.basename(relpath)[:-3]}"
    return relpath, kind, target, text, name, found


def sync(repo, vault, files, dry_run=False, now=None):
    now = now or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    index = os.path.join(vault, FOLDER, INDEX)
    if not os.path.isfile(index):
        raise SyncError(f"index note not found: {index}")
    if not files:
        files = sorted(p for prefix in KINDS for p in git(repo, "ls-files", "--", prefix).splitlines()
                       if p.endswith(".md") and "/" not in p[len(prefix):])
    files = [f.replace("\\", "/") for f in files]
    plans = [prepare(repo, f, now) for f in files]  # check every file before writing any

    results = []
    for relpath, kind, target, text, name, found in plans:
        path = os.path.join(vault, *target.split("/")) + ".md"
        old = None
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                old = f.read()
        if old is not None and without_generated(old) == without_generated(text):
            status = "unchanged"
        elif dry_run:
            status = "would write"
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            status = "written"
        results.append(Result(relpath, status, target, name, found, kind[0]))
    update_index(index, results, dry_run)
    return results


def link(target, kind):
    return f"[[{target}\\|{'design' if kind == 'design-specs' else 'plan'}]]"


def found_cell(found):
    return "on main" if found == "on main" else f"branch `{found[len('branch '):]}`"


def stem(target):
    return re.sub(r"-design$", "", target.rsplit("/", 1)[1])


def update_index(index, results, dry_run):
    """Add a row per new story, fill in a missing link, and refresh each row's Found."""
    with open(index, encoding="utf-8") as f:
        lines = f.read().split("\n")
    start = lines.index(SECTION)
    rows = [i for i in range(start + 1, len(lines)) if lines[i].startswith("|")]
    rows = [i for i in rows if i <= rows[0] + rows.index(i)]  # the first table only
    body_rows, last = rows[2:], rows[-1]
    cells = {i: [c.strip() for c in CELL_SPLIT.split(lines[i])[1:-1]] for i in body_rows}
    new = []
    # Plans first, so a pair's row takes the plan's name and Found.
    for r in sorted(results, key=lambda r: r.kind != "story-plans"):
        col = 1 if r.kind == "design-specs" else 2
        hits = [i for i in cells if f"[[{r.target}\\|" in cells[i][col] or f"[[{r.target}]]" in cells[i][col]]
        if not hits:
            partner = 2 if col == 1 else 1
            hits = [i for i in cells if cells[i][col] == "none" and f"/{stem(r.target)}\\|" in
                    cells[i][partner].replace("-design\\|", "\\|")][:1]
            for i in hits:
                cells[i][col] = link(r.target, r.kind)
        if not hits:
            row = [r.label, "none", "none", found_cell(r.found)]
            row[col] = link(r.target, r.kind)
            new.append(row)
            cells[("new", len(new))] = row
            continue
        for i in hits:
            if r.kind == "story-plans" or cells[i][2] == "none":
                cells[i][3] = found_cell(r.found)

    out = list(lines)
    for i in body_rows:
        out[i] = "| " + " | ".join(cells[i]) + " |"
    out[last + 1:last + 1] = ["| " + " | ".join(row) + " |" for row in new]
    if out != lines and not dry_run:
        with open(index, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(out))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*", help="specs or plans to copy (default: all in this checkout)")
    ap.add_argument("--vault", default=os.environ.get("OBSIDIAN_VAULT", DEFAULT_VAULT),
                    help="the vault's root folder (default: $OBSIDIAN_VAULT or ~/OneDrive/Documents/obsidian)")
    ap.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    args = ap.parse_args(argv)
    try:
        repo = git(os.getcwd(), "rev-parse", "--show-toplevel")
        files = [os.path.relpath(os.path.abspath(f), repo).replace("\\", "/") for f in args.files]
        results = sync(repo, args.vault, files, args.dry_run)
    except SyncError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for r in results:
        print(f"{r.status:12} {r.kind}/{os.path.basename(r.relpath)}  ({r.found})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
