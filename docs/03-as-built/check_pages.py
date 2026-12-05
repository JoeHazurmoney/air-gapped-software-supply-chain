"""Check the as-built pages: sentence length, banned words, leaks, links, skeleton.

Usage: python docs/03-as-built/check_pages.py [files...]
With no files, checks every docs/03-as-built/*.md. Exit 0 if clean, 1 otherwise,
with one `file:line: message` per problem. Standard library only.
"""
import glob
import os
import re
import sys

MAX_WORDS = 20
BANNED = re.compile(r"government|military", re.I)
VAULT_LEAK = re.compile(r"(?<![A-Za-z])[A-Za-z]:[/\\]|obsidian://")
SECRETS = [
    re.compile(r"glpat-[A-Za-z0-9_-]+"),
    # A value that starts with {{ or $ is a template or variable, not a secret.
    re.compile(r"PRIVATE-TOKEN:[ \t]*(?![\"']?(?:\{\{|\$))\S+", re.I),
    re.compile(r"password:[ \t]*(?![\"']?(?:\{\{|\$))\S+", re.I),
    re.compile(r"-----BEGIN"),
    re.compile(r"glrt-[A-Za-z0-9_-]+"),
    # Same rule as above: Bearer followed by a value that is not a template.
    re.compile(r"\bBearer[ \t]+(?![\"']?(?:\{\{|\$|<))[A-Za-z0-9._~+/=-]{8,}"),
]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)[^)]*\)")
BACKTICK = re.compile(r"`([^`\n]+)`")
PATH_PREFIXES = ("lab/", "catalog/", "docs/", ".github/")
PLACEHOLDER_CHARS = set("*<>{} ")
STAGE_FILE = re.compile(r"^\d\d-.*\.md$")
# Numbered like stages, but they are not stages, so they skip the skeleton.
NOT_STAGE_PAGES = {
    "11-lab-vs-production.md",
}
HEADINGS = [
    "## What it's for",
    "## How it works",
    "## Key decisions",
    "## What was proven",
    "## Lab versus production",
    "## Limits and open items",
    "## Where the code is",
]
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TABLE_SEPARATOR = re.compile(r"^\|?[\s:|-]+\|[\s:|-]*$")
SENTENCE_END = re.compile(r"[.!?][)\"'\]]*\s+")


def _blank_comments(text):
    """Replace HTML comments with spaces, keeping newlines so line numbers hold."""
    return re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def _prose_lines(lines):
    """Yield (lineno, line) for lines outside fenced code blocks."""
    fence = None
    for i, line in enumerate(lines, 1):
        stripped = line.lstrip()
        marker = stripped[:3]
        if fence is None and marker in ("```", "~~~"):
            fence = marker
            continue
        if fence is not None:
            if marker == fence:
                fence = None
            continue
        yield i, line


def _table_cells(rows):
    """Yield (lineno, cell text) for the body cells of one table.

    Skips the header row and the separator row. Code spans become one word,
    so a `|` inside code does not split a cell.
    """
    body = list(rows)
    if len(body) > 1 and TABLE_SEPARATOR.match(body[1][1].strip()):
        body = body[2:]
    else:
        body = body[1:]
    for i, line in body:
        line = BACKTICK.sub("code", line.strip())
        for cell in re.split(r"(?<!\\)\|", line):
            cell = cell.strip()
            if cell:
                yield i, cell


def _paragraphs(lines):
    """Group prose lines into (start_lineno, text). Skip headings.

    Table body cells are yielded one by one, each as its own paragraph.
    """
    para, start = [], None
    table = []

    def flush():
        nonlocal para, start
        if para:
            yield start, " ".join(para)
        para, start = [], None

    for i, line in _prose_lines(lines):
        s = line.strip()
        if s.startswith("|"):
            yield from flush()
            table.append((i, line))
            continue
        if table:
            yield from _table_cells(table)
            table = []
        if not s:
            yield from flush()
            continue
        if s.startswith("#"):
            yield from flush()
            continue
        if LIST_MARKER.match(line):
            yield from flush()
            line = LIST_MARKER.sub("", line)
        s = re.sub(r"^>\s?", "", line.strip())
        if start is None:
            start = i
        para.append(s)
    yield from flush()
    if table:
        yield from _table_cells(table)


def _check_sentences(lines):
    problems = []
    for start, text in _paragraphs(lines):
        text = text.replace("**", "")
        pos = 0
        for m in list(SENTENCE_END.finditer(text)) + [None]:
            end = m.end() if m else len(text)
            sentence = text[pos:end]
            pos = end
            n = len(sentence.split())
            if n > MAX_WORDS:
                snippet = " ".join(sentence.split()[:6])
                problems.append((start, f"sentence has {n} words (max {MAX_WORDS}): {snippet} ..."))
    return problems


def _check_skeleton(lines):
    found = {}
    for i, line in _prose_lines(lines):
        h = line.rstrip()
        if h in HEADINGS and h not in found:
            found[h] = i
    problems = [(1, f"missing heading: {h}") for h in HEADINGS if h not in found]
    present = [h for h in HEADINGS if h in found]
    for prev, cur in zip(present, present[1:]):
        if found[cur] < found[prev]:
            problems.append((found[cur], f"heading out of order: {cur} comes before {prev}"))
    return problems


def check_text(path, text, repo_root, skeleton=None):
    """Return a list of `path:line: message` strings for problems in `text`.

    `skeleton` forces the stage-skeleton check on (True) or off (False).
    None decides by file name: a stage page has it, other pages do not.
    """
    raw_lines = text.splitlines()
    lines = _blank_comments(text).splitlines()
    found = []  # (line, message)

    # Leaks and secrets: checked everywhere, comments included.
    for i, line in enumerate(raw_lines, 1):
        if VAULT_LEAK.search(line):
            found.append((i, "vault path or obsidian:// link (pages must not need the vault)"))
        for pat in SECRETS:
            if pat.search(line):
                found.append((i, f"possible secret: matches {pat.pattern}"))

    for i, line in enumerate(lines, 1):
        m = BANNED.search(line)
        if m:
            found.append((i, f"banned word: {m.group(0)}"))

    found.extend(_check_sentences(lines))

    # An odd number of backticks on a line means a code span runs onto the next line.
    # Markdown then renders it as a blank or as stray text, so the reader loses the code.
    for i, line in _prose_lines(lines):
        if line.count("`") % 2:
            found.append((i, "code span crosses a line (odd number of backticks)"))

    base = os.path.dirname(os.path.abspath(path))
    for i, line in _prose_lines(lines):
        for m in LINK.finditer(line):
            target = m.group(1)
            if target.startswith("#") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
                continue
            target = target.split("#", 1)[0]
            if target and not os.path.exists(os.path.normpath(os.path.join(base, target))):
                found.append((i, f"broken link: {m.group(1)}"))
        for m in BACKTICK.finditer(line):
            code = m.group(1)
            if PLACEHOLDER_CHARS & set(code) or not code.startswith(PATH_PREFIXES):
                continue
            code = re.sub(r"::.*$|#.*$|:\d+(?:-\d+)?$", "", code)
            full = os.path.join(repo_root, code)
            ok = os.path.isdir(full) if code.endswith("/") else os.path.exists(full)
            if not ok:
                found.append((i, f"repo path not found: {m.group(1)}"))

    name = os.path.basename(path)
    if skeleton is None:
        skeleton = bool(STAGE_FILE.match(name)) and name not in NOT_STAGE_PAGES
    if skeleton:
        found.extend(_check_skeleton(lines))

    found.sort(key=lambda p: p[0])
    return [f"{path}:{n}: {msg}" for n, msg in found]


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(os.path.dirname(here))
    files = argv or sorted(glob.glob(os.path.join(here, "*.md")))
    problems = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            problems.extend(check_text(f, fh.read(), repo_root))
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
