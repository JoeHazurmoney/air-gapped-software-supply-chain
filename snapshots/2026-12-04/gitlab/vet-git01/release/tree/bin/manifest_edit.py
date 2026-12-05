"""Edit a release manifest as text, so people's comments and layout survive (story P1-F1-S8).

Owners edit the manifest by hand and write comments in it. If the bot loaded it and dumped it
again, every comment would be gone and the diff would be noise. So the bot changes lines and
nothing else, then parses before and after to prove it touched only what it meant to.

Three pure functions, no I/O:
- `move_pin` rewrites one entry's `pinned:` value. The new value comes from `resolve`'s
  `pin_moves`. For an image that is the catalog's INDEX digest or its tag, never a platform
  digest. A pin keeps its form, so `v19.6.1` is moved to `v19.7.0`, not to a bare number.
- `owner_edits` finds the entries an owner changed on the bot's branch. The caller passes the
  manifest in the bot's last commit and the manifest on the branch now.
- `apply_owner_edits` puts those entries back on a freshly built manifest, so the owner's
  version wins over the bot's.

Only the block-style entry `- catalog: <id>` is edited. Another layout is refused, never
guessed at. Failures raise `EditError`, with code NOT_RESOLVED (the code `resolve` uses for a
manifest entry the bot can't act on). Nothing in the spec's list is closer.

Python 3.12, standard library plus PyYAML.
"""
import re

import yaml

CODE = "NOT_RESOLVED"
_ENTRY = re.compile(
    r"""^(?P<dash>[ \t]*)-[ \t]+(?P<key>)catalog:[ \t]*(?P<q>["']?)(?P<id>[^\s"'#]+)(?P=q)"""
    r"""[ \t]*(?:\#.*)?$""")
_PIN = re.compile(
    r"""^(?P<head>[ \t]*pinned:[ \t]*)(?P<val>"[^"]*"|'[^']*'|\S(?:.*?\S)?)?"""
    r"""(?P<tail>[ \t]+\#.*)?$""")


class EditError(Exception):
    """A manifest edit the bot won't make. `code` is the short name it reports."""

    def __init__(self, message, code=CODE):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


# ---- Reading ----

def _entries(text):
    """The parsed entries, as a list. Raises EditError if the text isn't a manifest."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EditError("the manifest is not valid YAML: %s" % exc)
    entries = doc.get("entries") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) and "catalog" in e for e in entries):
        raise EditError("the manifest has no list of entries with a catalog id")
    return entries


def _by_id(text):
    out = {}
    for entry in _entries(text):
        cid = entry["catalog"]
        if cid in out:
            raise EditError("%s is listed more than once" % cid)
        out[cid] = entry
    return out


def _split(text):
    """Lines with their endings, and the ending the file uses for new lines."""
    return text.splitlines(keepends=True), ("\r\n" if "\r\n" in text else "\n")


def _bare(line):
    return line.rstrip("\r\n")


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def _is_filler(line):
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _find_block(lines, catalog_id):
    """(first, end, key_col) of the entry's lines. `end` is one past its last content line.

    Blank and comment lines after the last key stay outside the block, so a comment that
    introduces the next entry is never taken for this one's.
    """
    starts = []
    for i, line in enumerate(lines):
        m = _ENTRY.match(_bare(line))
        if m and m.group("id") == catalog_id:
            starts.append((i, m))
    if len(starts) != 1:
        raise EditError("found %d entries written as '- catalog: %s', need exactly one"
                        % (len(starts), catalog_id))
    first, m = starts[0]
    dash = len(m.group("dash").expandtabs())
    end = first + 1
    for j in range(first + 1, len(lines)):
        if _is_filler(lines[j]):
            continue
        if _indent(lines[j]) <= dash:
            break
        end = j + 1
    return first, end, m.start("key")


# ---- Moving a pin ----

def _quote_for(new, style):
    """`new` written the way the old value was: plain, 'single' or "double"."""
    if style in ("'", '"'):
        if style in new or "\\" in new or "\n" in new:
            raise EditError("the new pin %r has a character that can't sit in %s quotes" % (new, style))
        return style + new + style
    # A plain value must read back as the same text. `10.3` would become a number.
    if yaml.safe_load(new) == new and " #" not in new and ": " not in new and new == new.strip():
        return new
    if '"' in new or "\\" in new or "\n" in new:
        raise EditError("the new pin %r can't be written safely" % (new,))
    return '"' + new + '"'


def _rewrite_pin(text, catalog_id, new, old=None):
    lines, _ = _split(text)
    first, end, key_col = _find_block(lines, catalog_id)
    hits = [i for i in range(first + 1, end)
            if _indent(lines[i]) == key_col and lines[i].lstrip().startswith("pinned:")]
    if len(hits) != 1:
        raise EditError("%s has %d 'pinned:' lines, need exactly one" % (catalog_id, len(hits)))
    i = hits[0]
    eol = lines[i][len(_bare(lines[i])):]
    m = _PIN.match(_bare(lines[i]))
    if not m or not m.group("val"):
        raise EditError("can't read the pinned value of %s on one line" % catalog_id)
    val = m.group("val")
    style = val[0] if val[0] in "'\"" else ""
    current = val[1:-1] if style else val
    if old is not None and current != old:
        raise EditError("%s is pinned at %r, not %r. The manifest changed under the bot"
                        % (catalog_id, current, old))
    lines[i] = m.group("head") + _quote_for(new, style) + (m.group("tail") or "") + eol
    return "".join(lines)


def move_pin(text, catalog_id, old, new):
    """Return `text` with `catalog_id`'s pin moved from `old` to `new`, and nothing else changed.

    `old` is checked so a manifest that moved since the bot read it is refused. After the edit
    both texts are parsed, and only that entry's pin may differ.
    """
    before = _by_id(text)
    if catalog_id not in before:
        raise EditError("%s is not an entry of the manifest" % catalog_id)
    out = _rewrite_pin(text, catalog_id, new, old)
    after = _by_id(out)
    want = {cid: (dict(e, pinned=new) if cid == catalog_id else e) for cid, e in before.items()}
    if after != want or list(after) != list(before):
        raise EditError("moving the pin of %s changed something else" % catalog_id)
    return out


# ---- Owner edits ----

def owner_edits(bot_text, branch_text):
    """{catalog id: entry} for entries the owner changed since the bot's last commit.

    An entry the owner added or changed maps to its parsed form on the branch. An entry the
    owner removed maps to None, so the bot doesn't put it back. Order, comments and top-level
    keys are not compared: the bot never moves them.
    """
    bot, branch = _by_id(bot_text), _by_id(branch_text)
    edits = {cid: e for cid, e in branch.items() if bot.get(cid) != e}
    edits.update({cid: None for cid in bot if cid not in branch})
    return edits


def _render(entry, dash, eol):
    """An entry as block text, with nested values in flow style like the real manifests."""
    keys = ["catalog"] + [k for k in entry if k != "catalog"]
    out = []
    for n, key in enumerate(keys):
        value = yaml.safe_dump(entry[key], default_flow_style=True, sort_keys=False,
                               allow_unicode=True, width=10 ** 9).rstrip("\n")
        value = value[:-4] if value.endswith("\n...") else value
        lead = dash + "- " if n == 0 else dash + "  "
        out.append("%s%s: %s%s" % (lead, key, value, eol))
    return out


def apply_owner_edits(text, edits):
    """Put the owner's entries on `text`, the manifest the bot just built.

    A changed pin is a one-line edit, so the comments around it stay. Any other change
    replaces the entry's lines. A new entry goes after the last one. `edits` is the result of
    `owner_edits`.
    """
    current = _by_id(text)
    for cid, edit in edits.items():
        lines, eol = _split(text)
        have = current.get(cid)
        if edit is None:
            if have is not None:
                first, end, _ = _find_block(lines, cid)
                text = "".join(lines[:first] + lines[end:])
        elif have is None:
            text = _append(lines, edit, eol)
        elif have != edit:
            same_but_pin = (isinstance(edit.get("pinned"), str) and "pinned" in have
                            and dict(have, pinned=edit["pinned"]) == edit)
            if same_but_pin:
                text = _rewrite_pin(text, cid, edit["pinned"])
            else:
                first, end, _ = _find_block(lines, cid)
                dash = _ENTRY.match(_bare(lines[first])).group("dash")
                text = "".join(lines[:first] + _render(edit, dash, eol) + lines[end:])
        current = _by_id(text)
    want = {cid: e for cid, e in edits.items() if e is not None}
    if any(current.get(cid) != e for cid, e in want.items()) or any(cid in current for cid, e in edits.items() if e is None):
        raise EditError("the owner's entries did not land as written")
    return text


def _append(lines, entry, eol):
    last = None
    for i, line in enumerate(lines):
        if _ENTRY.match(_bare(line)):
            last = i
    if last is None:
        raise EditError("no entry written as '- catalog: <id>' to add the new one after")
    first, end, _ = _find_block(lines, _ENTRY.match(_bare(lines[last])).group("id"))
    dash = _ENTRY.match(_bare(lines[first])).group("dash")
    if not lines[end - 1].endswith("\n"):
        lines[end - 1] += eol
    return "".join(lines[:end] + _render(entry, dash, eol) + lines[end:])
