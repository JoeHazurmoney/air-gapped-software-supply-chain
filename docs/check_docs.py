"""Check the whole documentation set against the writing rules.

Usage: python docs/check_docs.py [--inbound] [--list-unproven] [files...]
With no files, checks every *.md under docs/ except superpowers/ and presentation/.
Those two folders are always skipped, even when named. Output is one
`file:line: message` per problem. Exit 0 if clean, 1 otherwise.
--inbound also checks links from lab/, catalog/, .github/ and the repo root into docs/.
--list-unproven prints each "Not yet proven" block and checks nothing.
Standard library only. It reuses the rules in check_pages.py and check_guide.py.
"""
import argparse
import os
import re
import sys
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "03-as-built"))
sys.path.insert(0, os.path.join(HERE, "05-rebuild"))
import check_guide  # noqa: E402
import check_pages  # noqa: E402

EXEMPT_FOLDERS = ("superpowers", "presentation")
DIAGRAM_FOLDERS = ("02-design", "03-as-built")
GLOSSARY = "docs/06-reference/glossary.md"
# Acronyms a moderately technical reader knows. Anything else needs a glossary row.
KNOWN_ACRONYMS = frozenset(
    "URL API HTTP HTTPS SSH TLS DNS DHCP CPU RAM PDF JSON YAML HTML UTC VM OS ID IP CLI UI OK "
    "TODO README LICENSE NIST".split()
)
ACRONYM = re.compile(r"(?<![A-Za-z0-9_])[A-Z]{3,}(?![A-Za-z0-9_])")
QUOTE_MARKS = re.compile(r"^\s*(?:>[ ]?)+")
WIKILINK = re.compile(r"\[\[[^\]\n]+\]\]")
CODE_SPAN = re.compile(r"`[^`\n]*`")
LINK = re.compile(r"(\[[^\]]*\])\(([^)\s]+)[^)]*\)")
# Group 1 is a <wrapped> target (spaces allowed), group 2 a plain one.
ANGLE_LINK = re.compile(r"\[[^\]]*\]\((?:<([^>\n]+)>|([^)\s<]+))[^)]*\)")
BARE_URL =re.compile(r"https?://\S+")
SCOPES = ("Lab only", "Mostly lab", "Carries to production")
RUNBOOK_HEADINGS = (
    "## When to use it",
    "## Before you start",
    "## Check it worked",
    "## If something goes wrong",
)
UNPROVEN = "> **Not yet proven.**"
INBOUND_SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", ".superpowers", "docs"}


def _rel(path, root):
    return os.path.relpath(os.path.abspath(path), os.path.abspath(root)).replace(os.sep, "/")


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def _doc_parts(path, root):
    """Return (folder, name) for a page under docs/, or None when it is not checked."""
    parts = _rel(path, root).split("/")
    if len(parts) < 2 or parts[0] != "docs" or parts[1] in EXEMPT_FOLDERS:
        return None
    return (parts[1] if len(parts) > 2 else ""), parts[-1]


def glossary_acronyms(root):
    """The acronyms in the glossary's `## Acronyms` table, or None if there is no glossary."""
    text = _read(os.path.join(root, *GLOSSARY.split("/")))
    if text is None:
        return None
    found, in_section = set(), False
    for _, line in check_pages._prose_lines(text.splitlines()):
        if line.startswith("#"):
            in_section = line.lstrip("#").strip().lower() == "acronyms" and line.startswith("## ")
        elif in_section and line.lstrip().startswith("|"):
            first_cell = line.strip().strip("|").split("|")[0]
            found.update(ACRONYM.findall(first_cell))
    return found


def _check_acronyms(lines, known):
    found = []
    for i, line in check_guide._prose_lines(lines):
        line = CODE_SPAN.sub(" ", line)
        line = LINK.sub(r"\1", BARE_URL.sub(" ", line))
        for word in dict.fromkeys(ACRONYM.findall(line)):
            if word not in KNOWN_ACRONYMS and word not in known:
                found.append((i, f"acronym {word} is not in the glossary ({GLOSSARY}), under Acronyms"))
    return found


def _sentence_lines(lines):
    """The lines with list items, their continuations and table rows blanked.

    Lists, tables and code are exempt from the sentence limit. Line numbers hold.
    """
    prose = {i for i, _ in check_pages._prose_lines(lines)}
    out, in_list = [], False
    for i, line in enumerate(lines, 1):
        # Blockquote markers come off first, so `> - item` and `> | a |` count as a list and a table.
        body = QUOTE_MARKS.sub("", line)
        quoted = body != line
        if i not in prose:
            out.append(line)
        elif quoted and not body.strip():
            in_list = False
            out.append("")
        elif body.lstrip().startswith("|"):
            out.append("")
        elif check_pages.LIST_MARKER.match(body):
            in_list = True
            out.append("")
        elif in_list and body.strip() and body[0] in (" ", "	"):
            out.append("")
        else:
            if body.strip():
                in_list = False
            out.append(line)
    return out


def _check_links(path, lines):
    """Broken file links. Targets may be <wrapped> and %-escaped (%20 is a space)."""
    base = os.path.dirname(os.path.abspath(path))
    found = []
    for i, line in check_pages._prose_lines(lines):
        for m in ANGLE_LINK.finditer(line):
            shown = m.group(1) if m.group(1) is not None else m.group(2)
            target = unquote(shown)
            if target.startswith("#") or check_guide.SCHEME.match(target):
                continue
            target = target.split("#", 1)[0]
            if target and not os.path.exists(os.path.normpath(os.path.join(base, target))):
                found.append((i, f"broken link: {shown}"))
    return found


def _check_anchors(path, text, lines):
    page_dir = os.path.dirname(os.path.abspath(path))
    own = check_guide.heading_slugs(text)
    cache = {}
    found = []
    for i, line in check_guide._prose_lines(lines):
        for m in LINK.finditer(CODE_SPAN.sub(" ", line)):
            target = m.group(2)
            if check_guide.SCHEME.match(target) or "#" not in target:
                continue
            target_path, anchor = check_guide._resolve(page_dir, target)
            if target_path is None:
                slugs = own
            elif target_path.lower().endswith(".md") and os.path.isfile(target_path):
                if target_path not in cache:
                    cache[target_path] = check_guide.heading_slugs(_read(target_path) or "")
                slugs = cache[target_path]
            else:
                continue
            if anchor and anchor not in slugs:
                found.append((i, f"anchor not found: {target}"))
    return found


def _check_runbook(lines):
    found = []
    scope = lab = None
    headings = set()
    for i, line in check_pages._prose_lines(lines):
        if line.startswith("**Scope:**") and scope is None:
            scope = (i, line[len("**Scope:**"):].strip())
        elif line.startswith("**In the lab:**") and lab is None:
            lab = i
        headings.add(line.rstrip())
    if scope is None:
        found.append((1, "missing line: **Scope:** Lab only, Mostly lab or Carries to production"))
    elif not any(s in scope[1] for s in SCOPES):
        found.append((scope[0], f"**Scope:** must say one of: {', '.join(SCOPES)}"))
    elif "Carries to production" in scope[1] and lab is None:
        found.append((scope[0], "a runbook that carries to production needs a line starting **In the lab:**"))
    found.extend((1, f"missing heading: {h}") for h in RUNBOOK_HEADINGS if h not in headings)
    return found


def check_file(path, root):
    """Return (line, message) pairs for one page, sorted by line."""
    parts = _doc_parts(path, root)
    text = _read(path)
    if parts is None:
        return []
    if text is None:
        return [(1, "cannot read file (missing, or not valid UTF-8)")]
    folder, name = parts
    lines = check_pages._blank_comments(text).splitlines()
    found = []

    # check_pages gets the text with the user-path placeholder masked, as check_guide does.
    masked = check_guide.HOME_FOLDER.sub(check_guide.HOME_MASK, text)
    for message in check_pages.check_text(path, masked, root, skeleton=False):
        line, msg = check_guide._split_message(path, message)
        # check_pages does not unquote link targets, so this module checks links itself.
        if msg.startswith(("sentence has", "broken link")) or check_guide._ignored_runtime_path(msg):
            continue
        found.append((line, msg))
    found.extend(_check_links(path, lines))

    found.extend(check_pages._check_sentences(_sentence_lines(lines)))
    found.extend(_check_anchors(path, text, lines))
    for i, line in check_guide._prose_lines(lines):
        if WIKILINK.search(CODE_SPAN.sub(" ", line)):
            found.append((i, "wikilink [[...]] (use a normal Markdown link)"))

    known = glossary_acronyms(root)
    if known is not None:
        found.extend(_check_acronyms(lines, known))

    if folder in DIAGRAM_FOLDERS and name != "README.md":
        if not any(l.lstrip().startswith(("```mermaid", "~~~mermaid")) for l in lines):
            found.append((1, "page has no Mermaid diagram"))
    if folder == "04-runbooks" and name != "README.md":
        found.extend(_check_runbook(lines))

    found.sort(key=lambda p: p[0])
    return found


def unproven_blocks(text):
    """Return (line, first line of text) for each `> **Not yet proven.**` block."""
    lines = text.splitlines()
    return [(i, line.strip()) for i, line in check_pages._prose_lines(lines) if line.startswith(UNPROVEN)]


def check_inbound(root):
    """Return `file:line: message` for links from outside docs/ that break inside docs/."""
    docs = os.path.normcase(os.path.abspath(os.path.join(root, "docs")))
    problems = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in INBOUND_SKIP_DIRS)
        for name in sorted(files):
            if not name.lower().endswith(".md"):
                continue
            path = os.path.join(folder, name)
            text = _read(path) or ""
            lines = check_pages._blank_comments(text).splitlines()
            for i, line in check_guide._prose_lines(lines):
                for m in LINK.finditer(CODE_SPAN.sub(" ", line)):
                    target = m.group(2)
                    if check_guide.SCHEME.match(target) or target.startswith("#"):
                        continue
                    target_path, anchor = check_guide._resolve(folder, target)
                    if os.path.normcase(target_path) != docs and not os.path.normcase(target_path).startswith(docs + os.sep):
                        continue
                    shown = f"{_rel(path, root)}:{i}"
                    if not os.path.exists(target_path):
                        problems.append(f"{shown}: broken link into docs: {target}")
                    elif anchor and target_path.lower().endswith(".md"):
                        if anchor not in check_guide.heading_slugs(_read(target_path) or ""):
                            problems.append(f"{shown}: anchor not found: {target}")
    return problems


def _all_pages(root):
    pages = []
    for folder, dirs, files in os.walk(os.path.join(root, "docs")):
        dirs[:] = sorted(d for d in dirs if not (folder == os.path.join(root, "docs") and d in EXEMPT_FOLDERS))
        pages.extend(os.path.join(folder, f) for f in sorted(files) if f.lower().endswith(".md"))
    return pages


def _expand(args, root):
    """Replace each directory argument with its *.md files (recursive, sorted).

    Exempt folders are dropped later by _doc_parts, as in the no-argument run.
    """
    files = []
    for arg in args:
        if not os.path.isdir(arg):
            files.append(arg)
            continue
        for folder, dirs, names in os.walk(arg):
            dirs.sort()
            files.extend(os.path.join(folder, n) for n in sorted(names) if n.lower().endswith(".md"))
    return files


def main(argv, root=None):
    parser = argparse.ArgumentParser(description="Check the documentation set.")
    parser.add_argument("--inbound", action="store_true", help="also check links from outside docs/ into docs/")
    parser.add_argument("--list-unproven", action="store_true", help="list the Not yet proven blocks")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    root = root or os.path.dirname(HERE)

    files = _expand(args.files, root) if args.files else _all_pages(root)
    files = [f for f in files if _doc_parts(f, root) is not None]
    problems = []
    if args.list_unproven:
        for f in files:
            problems.extend(f"{_rel(f, root) if not args.files else f}:{n}: {text}"
                            for n, text in unproven_blocks(_read(f) or ""))
        for p in problems:
            print(p)
        return 0
    for f in files:
        shown = f if args.files else _rel(f, root)
        problems.extend(f"{shown}:{n}: {msg}" for n, msg in check_file(f, root))
    if args.inbound:
        problems.extend(check_inbound(root))
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
