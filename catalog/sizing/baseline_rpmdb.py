#!/usr/bin/env python3
"""Pull the baseline bootc images and extract each one's rpm database, with no podman and no mount.

Story P1-F1-S10 (#203). The finisher needs a baseline root for `measure.py --rpm-only`, and the
job image has skopeo but not podman. run.sh does the same job with `podman create` and `podman cp`.

    python3 catalog/sizing/baseline_rpmdb.py <dest>

pulls every `baseline.images` ref from candidates.yaml into <dest>/root1, <dest>/root2, ... and prints

    SIZING_BASELINE_ROOTS=<dest>/root1 <dest>/root2
    SIZING_BASELINE_IMAGES=<ref1> <ref2>

(the two variables measure.py reads). Progress goes to stderr.

How the database is found (measured on almalinux-bootc, see the #203 probe):
  - The image is copied with `skopeo copy` as a dir: layout, by digest. skopeo refuses a tag plus a digest.
  - A bootc image has no usr/lib/sysimage/rpm. Its database is usr/lib/sysimage/rpm-ostree-base-db/rpmdb.sqlite.
    That file is a hard link to an ostree object, so the link target is read from the layers.
  - The newest layer's entry wins. A whiteout (.wh.<name>) or an opaque folder in a newer layer removes
    an older entry.
  - The result is written as <root>/usr/lib/sysimage/rpm/rpmdb.sqlite, the path measure.py's
    `rpm --root` calls and dnf read.
Standard library only; runs on Python 3.12 (the acquire-tools image) and later.
"""
import json
import os
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CANDIDATES = os.path.join(HERE, "candidates.yaml")

# Where an image keeps its rpm database, most preferred first.
SEARCH = [
    "usr/lib/sysimage/rpm-ostree-base-db/rpmdb.sqlite",
    "usr/share/rpm/rpmdb.sqlite",
    "usr/lib/sysimage/rpm/rpmdb.sqlite",
]
OUT_PATH = "usr/lib/sysimage/rpm/rpmdb.sqlite"
WHITEOUT = ".wh."
OPAQUE = ".wh..wh..opq"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
MAX_LINK_DEPTH = 10


def pull_ref(ref):
    """'repo:tag@sha256:x' -> 'repo@sha256:x'. skopeo refuses both a tag and a digest."""
    if "@" not in ref:
        raise ValueError(f"baseline image {ref!r} has no digest")
    name, digest = ref.split("@", 1)
    if ":" in name.rsplit("/", 1)[-1]:
        name = name.rsplit(":", 1)[0]
    return f"{name}@{digest}"


def skopeo_copy(src, dst):
    """Copy the linux/amd64 image at src (a docker:// ref) to the folder dst as a dir: layout."""
    p = subprocess.run(["skopeo", "copy", "--override-os", "linux", "--override-arch", "amd64", src, f"dir:{dst}"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"skopeo copy {src} failed ({p.returncode}): {p.stderr.strip()[:500]}")


def norm(name):
    """A tar member name as a plain relative path."""
    while name.startswith("./"):
        name = name[2:]
    return name.strip("/")


def open_layer(path):
    with open(path, "rb") as f:
        if f.read(4) == ZSTD_MAGIC:
            raise ValueError(f"layer {os.path.basename(path)} is zstd-compressed; only gzip or plain tar layers are read")
    return tarfile.open(path, "r:*")


def layer_paths(folder):
    """The layer blobs of a dir: layout, oldest first."""
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    return [os.path.join(folder, layer["digest"].split(":", 1)[-1]) for layer in manifest["layers"]]


def find_entries(layers):
    """{search path: (layer index, tar member)} for the entries that survive every newer layer."""
    state = {}
    for i, path in enumerate(layers):
        found, gone, opaque = {}, [], []
        with open_layer(path) as tf:
            for m in tf:
                name = norm(m.name)
                base, parent = posixpath.basename(name), posixpath.dirname(name)
                if base == OPAQUE:
                    opaque.append(parent)
                elif base.startswith(WHITEOUT):
                    gone.append(posixpath.join(parent, base[len(WHITEOUT):]))
                elif name in SEARCH:
                    found[name] = (i, m)
        # A layer's whiteouts hit the layers below it, never its own files.
        for p in list(state):
            if any(p == g or p.startswith(g + "/") for g in gone) or any(p.startswith(o + "/") for o in opaque):
                del state[p]
        state.update(found)
    return state


def materialize(layers, idx, member, out_path, depth=0):
    """Write the bytes of a tar member to out_path. A hard link is followed to its target, which is looked
    up in the same layer first, then in the older ones."""
    if depth > MAX_LINK_DEPTH:
        raise ValueError(f"hard links nest more than {MAX_LINK_DEPTH} deep at {member.name}")
    if member.isreg():
        with open_layer(layers[idx]) as tf, tf.extractfile(member) as src, open(out_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
        return
    if member.islnk():
        target = norm(member.linkname)
        for j in range(idx, -1, -1):
            hit = None
            with open_layer(layers[j]) as tf:
                for m in tf:
                    if norm(m.name) == target:
                        hit = m
            if hit is not None:
                return materialize(layers, j, hit, out_path, depth + 1)
        raise ValueError(f"{norm(member.name)} is a hard link to {target}, which no layer holds")
    raise ValueError(f"{norm(member.name)} is neither a file nor a hard link")


def extract(image_ref, dest):
    """Pull image_ref (repo:tag@sha256:... or repo@sha256:...) and write its rpm database to
    <dest>/usr/lib/sysimage/rpm/rpmdb.sqlite. Returns dest, the root that holds usr/lib/sysimage/rpm.
    Raises ValueError if the image has no rpm database (or a newer layer removed it)."""
    src = pull_ref(image_ref)
    parent = os.path.dirname(os.path.abspath(dest))
    os.makedirs(parent, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix=".baseline-pull-", dir=parent)
    try:
        skopeo_copy(f"docker://{src}", scratch)
        layers = layer_paths(scratch)
        state = find_entries(layers)
        for path in SEARCH:
            if path in state:
                idx, member = state[path]
                break
        else:
            raise ValueError(f"{image_ref} has no rpm database at {', '.join(SEARCH)}")
        out = os.path.join(dest, *OUT_PATH.split("/"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        part = out + ".part"
        try:
            materialize(layers, idx, member, part)
            os.replace(part, out)
        finally:
            if os.path.exists(part):
                os.remove(part)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return dest


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0].startswith("-"):
        print("usage: baseline_rpmdb.py <dest>", file=sys.stderr)
        return 2
    import yaml
    with open(CANDIDATES, encoding="utf-8") as f:
        images = yaml.safe_load(f)["baseline"]["images"]
    dest = os.path.abspath(argv[0])
    roots = []
    for n, ref in enumerate(images, 1):
        print(f"baseline {n}: {ref}", file=sys.stderr, flush=True)
        roots.append(extract(ref, os.path.join(dest, f"root{n}")))
    print("SIZING_BASELINE_ROOTS=" + " ".join(roots))
    print("SIZING_BASELINE_IMAGES=" + " ".join(images))
    return 0


if __name__ == "__main__":
    sys.exit(main())
