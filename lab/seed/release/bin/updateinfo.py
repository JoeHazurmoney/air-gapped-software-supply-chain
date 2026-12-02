"""Cut the vendor's advisory list down to the packages in the bundle (story P1-F6-S2).

A vendor's `updateinfo` lists every advisory for the whole repository. A bundle holds only some of
its packages. An advisory that names packages the target does not have would send a person looking
for fixes that are not there. So the bundle's copy keeps an advisory only if at least one of its
packages is in the bundle, and it lists only those packages. Everything else in a kept advisory
(severity, references, text) is copied as the vendor wrote it.

`read` opens the vendor file in any format the repo metadata uses. `filter_updateinfo` does the cut.
The XML comes from a vendor mirror, so a DOCTYPE is refused before any entity can be expanded.

Python 3.12, standard library only. It has no zstd module, so `.zst` goes through the `zstd` tool.
"""
import gzip
import lzma
from xml.parsers import expat
import xml.etree.ElementTree as ET


def read(path, run):
    """Return the bytes of an updateinfo file, whatever its compression.

    `run` is subprocess.run-shaped. A `zstd` failure raises ValueError.
    """
    if path.endswith(".zst"):
        done = run(["zstd", "-dc", path], capture_output=True, check=False)
        if done.returncode != 0:
            detail = (done.stderr or b"").decode("utf-8", "replace").strip()
            raise ValueError("zstd could not read %s: %s" % (path, detail))
        return done.stdout
    opener = gzip.open if path.endswith(".gz") else lzma.open if path.endswith(".xz") else open
    with opener(path, "rb") as f:
        return f.read()


def _refuse_doctype(*_args):
    raise ValueError("updateinfo has a DOCTYPE; refused")


def _parse(xml):
    # ElementTree's fast parser gives no hook for a DOCTYPE. So expat scans first, with a handler
    # that refuses one in any encoding, before any entity is read. Then ElementTree builds the tree.
    scan = expat.ParserCreate()
    scan.StartDoctypeDeclHandler = _refuse_doctype
    try:
        scan.Parse(xml, True)
        return ET.fromstring(xml)
    except (expat.ExpatError, ET.ParseError) as e:
        raise ValueError("updateinfo is not valid XML: %s" % e)


def filter_updateinfo(xml, present, types):
    """Keep the advisories that have a package in `present` (file names) and a wanted type.

    `types` is a list of advisory types, or None for all. Returns (new XML bytes, kept IDs in file
    order). In a kept advisory, packages not in `present` are removed, and so is a collection left
    with none.
    """
    root = _parse(xml)
    kept = []
    for update in list(root.findall("update")):
        if types is not None and update.get("type") not in types:
            root.remove(update)
            continue
        packages = 0
        for pkglist in update.findall("pkglist"):
            for collection in list(pkglist.findall("collection")):
                for package in list(collection.findall("package")):
                    if package.findtext("filename") in present:
                        packages += 1
                    else:
                        collection.remove(package)
                if collection.find("package") is None:
                    pkglist.remove(collection)
        if packages == 0:
            root.remove(update)
        else:
            kept.append(update.findtext("id"))
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True), kept
