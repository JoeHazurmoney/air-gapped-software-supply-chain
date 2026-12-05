"""Check the rebuild guide before and after its pages are written.

Usage: python docs/05-rebuild/check_guide.py [--sibling DIR] [--allow-pending] [--links-only] [files...]
With no files, checks docs/05-rebuild/*.md and docs/05-rebuild/proof/*.md, plus step coverage.
It runs check_pages.py's rules, then adds anchors, lab step links, files named in
code, the stage skeleton and the pending mark. Files under proof/ get the writing
rules only. --links-only runs just the link and anchor checks. Exit 0 if clean, 1
otherwise, with one `file:line: message` per problem. Standard library only.
"""
import argparse
import glob
import os
import posixpath
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "03-as-built"))
import check_pages  # noqa: E402

LAB_README = "lab/README.md"
PENDING = "<!-- snapshot-pending -->"
STAGE_HEADINGS = [
    "## What this stage builds",
    "## Before you start",
    "## Steps",
    "## What you should see",
    "## Compare with the lab as built",
    "## If it goes wrong",
]
SCRIPT_EXT = (".yml", ".yaml", ".ps1", ".sh", ".py")
SIBLING_PREFIXES = ("architecture-bootc-airgap/", "../architecture-bootc-airgap/")
CHECKED_PREFIXES = ("lab/", "catalog/", "docs/", "snapshots/", ".github/")
PLACEHOLDER_CHARS = set("<>{}*$~")
CODE_SPLIT = re.compile(r"[\s\"'|;&()=,]+")
BACKTICK = re.compile(r"`([^`\n]+)`")
LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
REMOTE_TARGET = re.compile(r"@[^/@]*:")
SUFFIX = re.compile(r"::.*$|#.*$|:\d+(?:-\d+)?$")
HOME_FOLDER = re.compile(r"[A-Za-z]:[\\/]Users[\\/]<user>[\\/]", re.I)
HOME_MASK = "USERHOME/"
DRIVE_PATH = re.compile(r"^[A-Za-z]:/")
STAGE_PAGE = re.compile(r"^\d\d-.*\.md$")

HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*$")
CLOSING_HASHES = re.compile(r"[ \t]+#+$")
STEP_HEADING = re.compile(r"^#{2,4} (\d+)\. ")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
CODE_SPAN = re.compile(r"`[^`\n]*`")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# The numbers a step citation names: "step 2", "steps 1-3", "steps 1 and 3".
# Digits after other words, as in "step 2 (#147)", are not step numbers.
STEP_TEXT = re.compile(r"[Ss]teps? (\d+(?:\s*(?:-|\u2013|to|and|,|&)\s*\d+)*)")
FENCE_OPEN = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
FENCE_CLOSE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
EMPHASIS_STAR = re.compile(r"\*+")
# Underscores at a word edge are emphasis marks. Those inside a word stay.
EMPHASIS_UNDERSCORE = re.compile(r"(?<!\w)_+|_+(?!\w)")
BARE_STEP = re.compile(r"\b[Ss]teps? \d+")


def github_slug(heading):
    """The anchor GitHub makes for a heading, before any duplicate suffix.

    GitHub slugs the rendered text, so links and emphasis marks count as their text.
    """
    heading = EMPHASIS_UNDERSCORE.sub("", EMPHASIS_STAR.sub("", MD_LINK.sub(r"\1", heading)))
    kept = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return kept.replace(" ", "-")


def _classified_lines(lines):
    """Yield (lineno, line, in_fence) for every line except the fence marker lines."""
    fence = None  # the opening run, such as "```" or "~~~~"
    for i, line in enumerate(lines, 1):
        if fence is None:
            m = FENCE_OPEN.match(line)
            # A backtick fence cannot have a backtick in its info string.
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                fence = m.group(1)
                continue
            yield i, line, False
        else:
            m = FENCE_CLOSE.match(line)
            # Only a bare line of the same character, at least as long, closes it.
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
                continue
            yield i, line, True


def _prose_lines(lines):
    """Yield (lineno, line) for lines outside fenced code blocks."""
    for i, line, in_fence in _classified_lines(lines):
        if not in_fence:
            yield i, line


def _fenced_lines(lines):
    """Yield (lineno, line) for lines inside fenced code blocks."""
    for i, line, in_fence in _classified_lines(lines):
        if in_fence:
            yield i, line


def _headings(text):
    """Yield (lineno, heading text, unique slug) for ATX headings outside fences."""
    seen = {}
    for i, line in _prose_lines(text.splitlines()):
        m = HEADING.match(line)
        if not m:
            continue
        title = CLOSING_HASHES.sub("", m.group(2))
        slug = github_slug(title)
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        yield i, line.strip(), (slug if count == 0 else f"{slug}-{count}")


def heading_slugs(text):
    """Map each heading's anchor to its line number."""
    return {slug: i for i, _, slug in _headings(text)}


def lab_steps(readme_text):
    """Map step number to (anchor, line) for the numbered headings of lab/README.md."""
    steps = {}
    for i, raw, slug in _headings(readme_text):
        m = STEP_HEADING.match(raw)
        if m:
            steps[int(m.group(1))] = (slug, i)
    return steps


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def _resolve(page_dir, target):
    """Split a link target into (absolute path or None for the page itself, anchor)."""
    path, _, anchor = target.partition("#")
    if not path:
        return None, anchor
    return os.path.normpath(os.path.join(page_dir, path)), anchor


def _lab_readme_path(repo_root):
    return os.path.normpath(os.path.join(repo_root, *LAB_README.split("/")))


def _blank(match):
    return " " * len(match.group(0))


def check_anchors_and_steps(path, text, repo_root):
    """Return (line, message) pairs for bad anchors and bad step citations."""
    page_dir = os.path.dirname(os.path.abspath(path))
    lab_path = os.path.normcase(os.path.abspath(_lab_readme_path(repo_root)))
    own_slugs = heading_slugs(text)
    steps = None
    found = []
    for i, line in _prose_lines(text.splitlines()):
        for m in LINK.finditer(line):
            link_text, target = m.group(1), m.group(2)
            if SCHEME.match(target):
                continue
            target_path, anchor = _resolve(page_dir, target)
            if target_path is None:
                slugs = own_slugs
            elif target_path.lower().endswith(".md") and os.path.isfile(target_path):
                slugs = heading_slugs(_read(target_path) or "")
            else:
                slugs = None
            if anchor and slugs is not None and anchor not in slugs:
                found.append((i, f"anchor not found: {target}"))
            if target_path is None or os.path.normcase(target_path) != lab_path:
                continue
            cite = STEP_TEXT.search(link_text)
            if not cite:
                continue
            if steps is None:
                steps = lab_steps(_read(target_path) or "")
            # "steps 1 to 9" cites every number after the word, not only the first.
            numbers = re.findall(r"\d+", cite.group(1))
            for n in numbers:
                if int(n) not in steps:
                    found.append((i, f"step {n} does not exist in {LAB_README}"))
            first = int(numbers[0])
            if first in steps and steps[first][0] != anchor:
                found.append((i, f"link says step {first} but points at {anchor or target}"))
        if "bootc-airgap" in line:
            continue
        bare = CODE_SPAN.sub(_blank, LINK.sub(_blank, line))
        for m in BARE_STEP.finditer(bare):
            n = m.group(0).split()[-1]
            found.append((i, f"step {n} cited without a link to {LAB_README}"))
    found.sort(key=lambda p: p[0])
    return found


def check_coverage(texts, repo_root):
    """Report every numbered lab step that no guide page links to by anchor."""
    lab_path = _lab_readme_path(repo_root)
    steps = lab_steps(_read(lab_path) or "")
    wanted = os.path.normcase(os.path.abspath(lab_path))
    linked = set()
    for page, text in texts.items():
        page_dir = os.path.dirname(os.path.abspath(page))
        for _, line in _prose_lines(text.splitlines()):
            for m in LINK.finditer(line):
                if SCHEME.match(m.group(2)):
                    continue
                target_path, anchor = _resolve(page_dir, m.group(2))
                if target_path and os.path.normcase(target_path) == wanted:
                    linked.add(anchor)
    return [
        f"{lab_path}:{line}: step {n} is not linked from any guide page"
        for n, (slug, line) in sorted(steps.items())
        if slug not in linked
    ]


def _skip_token(token):
    """True for placeholders, absolute paths and git-ignored runtime paths."""
    if PLACEHOLDER_CHARS & set(token):
        return True
    if token.startswith(("/", HOME_MASK)) or DRIVE_PATH.match(token):
        return True
    if token.startswith("lab/vendor"):
        return True
    for index, part in enumerate(token.split("/")):
        if part in (".", ".."):
            continue
        # .github is a real, tracked folder. Other dot names are runtime files.
        if part.startswith(".") and not (index == 0 and part == ".github"):
            return True
    return False


def name_index(repo_root):
    """The base names of every file in the repo, outside .git."""
    names = set()
    for _, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d != ".git"]
        names.update(files)
    return names


def _clean_token(token):
    # A trailing backslash is a line continuation, not part of the path.
    token = token.rstrip("\\").replace("\\", "/").rstrip(".,:;")
    # "file.yml:12" and "file.yml:12-20" point at lines. "@file" is an Ansible vars file.
    return LINE_SUFFIX.sub("", token).lstrip("@")


def _is_remote(token):
    """True for URLs and scp-style targets such as user@host:/tmp/x.sh."""
    return "://" in token or bool(REMOTE_TARGET.search(token))


def _inside_repo_path(token):
    """Normalise ./ and ../ parts. Return None when the path leaves the repo."""
    while token.startswith("./"):
        token = token[2:]
    if ".." in token.split("/"):
        token = posixpath.normpath(token)
        if token == ".." or token.startswith("../"):
            return None
    return token


def _check_file_token(token, repo_root, sibling, names):
    """Return a message when a path-like token in code names a missing file."""
    if _is_remote(token):
        return None
    token = _clean_token(token)
    if not token:
        return None
    for prefix in SIBLING_PREFIXES:
        if token.startswith(prefix):
            rest = token[len(prefix):]
            if sibling is None or _skip_token(rest):
                return None
            if not os.path.exists(os.path.join(sibling, *rest.split("/"))):
                return f"sibling file not found: {token}"
            return None
    token = _inside_repo_path(token)
    if not token:
        return None
    if not (token.startswith(CHECKED_PREFIXES) or token.endswith(SCRIPT_EXT)) or _skip_token(token):
        return None
    if "/" not in token:
        return None if token in names else f"file name not found anywhere in the repo: {token}"
    if not os.path.exists(os.path.join(repo_root, *token.split("/"))):
        return f"file not found: {token}"
    return None


def _check_prose_span(code, repo_root, sibling, names):
    """Return a message when a backticked name in prose names a missing file.

    check_pages already checks lab/, catalog/, docs/ and .github/ paths.
    """
    flat = SUFFIX.sub("", code.strip()).replace("\\", "/")
    if " " in flat:
        return None
    if flat.startswith(SIBLING_PREFIXES):
        return _check_file_token(flat, repo_root, sibling, names)
    if _skip_token(flat):
        return None
    if flat.startswith("snapshots/") or ("/" not in flat and flat.endswith(SCRIPT_EXT)):
        return _check_file_token(flat, repo_root, sibling, names)
    return None


def _check_named_files(lines, repo_root, sibling, names):
    found = []
    seen = set()

    def add(i, msg):
        if msg and (i, msg) not in seen:
            seen.add((i, msg))
            found.append((i, msg))

    for i, line in _fenced_lines(lines):
        for token in CODE_SPLIT.split(line):
            add(i, _check_file_token(token, repo_root, sibling, names))
    for i, line in _prose_lines(lines):
        for m in BACKTICK.finditer(line):
            add(i, _check_prose_span(m.group(1), repo_root, sibling, names))
    return found


def _check_stage_skeleton(lines):
    found = {}
    for i, line in _prose_lines(lines):
        h = line.rstrip()
        if h in STAGE_HEADINGS and h not in found:
            found[h] = i
    problems = [(1, f"missing heading: {h}") for h in STAGE_HEADINGS if h not in found]
    present = [h for h in STAGE_HEADINGS if h in found]
    for prev, cur in zip(present, present[1:]):
        if found[cur] < found[prev]:
            problems.append((found[cur], f"heading out of order: {cur} comes before {prev}"))
    return problems


def _in_folder(path, *names):
    """True when the file sits in a folder chain that ends with `names`."""
    folder = os.path.dirname(os.path.abspath(path))
    for name in reversed(names):
        if os.path.basename(folder) != name:
            return False
        folder = os.path.dirname(folder)
    return True


def _split_message(path, message):
    """Split a `path:line: text` string from check_pages into (line, text)."""
    line, _, text = message[len(path) + 1:].partition(": ")
    return int(line), text


def _ignored_runtime_path(message):
    """True for a check_pages 'repo path not found' about a git-ignored runtime path."""
    prefix = "repo path not found: "
    if not message.startswith(prefix):
        return False
    return _skip_token(message[len(prefix):].replace("\\", "/"))


def _format(path, found):
    return [f"{path}:{n}: {msg}" for n, msg in sorted(found, key=lambda p: p[0])]


def check_text(path, text, repo_root, *, sibling=None, allow_pending=False, paths=True, names=None):
    """Return `path:line: message` strings for problems in `text`, sorted by line.

    `paths=False` turns off the path, link, anchor and step checks, and the pending
    mark. Proof files use it, because a finding may quote a wrong path or the mark.
    `names` is an optional set of repo file names, so a run builds the index once.
    """
    masked = HOME_FOLDER.sub(HOME_MASK, text)
    found = []
    for message in check_pages.check_text(path, masked, repo_root, skeleton=False):
        line, msg = _split_message(path, message)
        if "broken link" in msg or "repo path not found" in msg:
            if not paths or _ignored_runtime_path(msg):
                continue
        found.append((line, msg))
    # check_pages._blank_comments is shared on purpose: both modules must treat comments alike.
    lines = check_pages._blank_comments(masked).splitlines()
    if paths:
        found.extend(check_anchors_and_steps(path, masked, repo_root))
        if names is None:
            names = name_index(repo_root)
        found.extend(_check_named_files(lines, repo_root, sibling, names))
        if not allow_pending:
            for i, line in enumerate(text.splitlines(), 1):
                if PENDING in line:
                    found.append((i, "snapshot section still pending (fill it in Task 12)"))
    if _in_folder(path, "docs", "05-rebuild") and STAGE_PAGE.match(os.path.basename(path)):
        found.extend(_check_stage_skeleton(lines))
    return _format(path, found)


def check_links(path, text, repo_root):
    """Return messages for broken relative links and anchors only."""
    found = []
    for message in check_pages.check_text(path, text, repo_root, skeleton=False):
        line, msg = _split_message(path, message)
        if "broken link" in msg:
            found.append((line, msg))
    found.extend(
        (line, msg) for line, msg in check_anchors_and_steps(path, text, repo_root)
        if msg.startswith("anchor not found")
    )
    return _format(path, found)


def _guide_dir():
    return os.path.dirname(os.path.abspath(__file__))


def main(argv):
    parser = argparse.ArgumentParser(description="Check the rebuild guide.")
    parser.add_argument("--sibling", metavar="DIR", help="check architecture-bootc-airgap paths under DIR")
    parser.add_argument("--allow-pending", action="store_true", help="accept the snapshot-pending mark")
    parser.add_argument("--links-only", action="store_true", help="check links and anchors only")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)

    here = _guide_dir()
    repo_root = os.path.dirname(os.path.dirname(here))
    guide_pages = sorted(glob.glob(os.path.join(here, "*.md")))
    files = args.files or guide_pages + sorted(glob.glob(os.path.join(here, "proof", "*.md")))
    names = None if args.links_only else name_index(repo_root)

    problems = []
    texts = {}
    for f in files:
        text = _read(f)
        if text is None:
            problems.append(f"{f}: cannot read file")
            continue
        texts[f] = text
        if args.links_only:
            # Proof files may quote a broken link, so they skip link checks too.
            if not _in_folder(f, "05-rebuild", "proof"):
                problems.extend(check_links(f, text, repo_root))
        else:
            problems.extend(check_text(
                f, text, repo_root, sibling=args.sibling, allow_pending=args.allow_pending,
                paths=not _in_folder(f, "05-rebuild", "proof"), names=names,
            ))
    if not args.files and not args.links_only:
        problems.extend(check_coverage({f: texts[f] for f in guide_pages if f in texts}, repo_root))
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
