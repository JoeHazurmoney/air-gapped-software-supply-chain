#!/usr/bin/env python3
"""The approved image a pilot pulls, read from a bundle's resolved.yaml (stories P1-F8-S2, P1-F8-S3).

The playbook asks this helper instead of typing a digest, so the bundle stays the one place that
says which image is approved.

    pilot_images.py image-ref --catalog NAME --platform PLATFORM   (resolved.yaml on stdin)
        prints {"catalog": NAME, "ref": REF, "digest": "sha256:<64 hex>"} on one line
    pilot_images.py bootc-pair --catalog NAME --platform PLATFORM  (resolved.yaml on stdin)
        prints {"catalog": NAME, "older": IMAGE, "newer": IMAGE} on one line, where IMAGE is
        {"ref": REF, "version": VERSION, "digest": "sha256:<64 hex>"}; the pair is the first and last
        image of the catalog on that platform, sorted by the numbers in the version
    pilot_images.py absent-ref --name STORE_NAME                   (resolved.yaml on stdin)
        prints STORE_NAME, but fails when a catalog with images, or an image store name, is that name

Exit 1 when a check fails. Every command writes its errors to stderr, one line each.
Python 3.12 and PyYAML, as in the acquire-tools image.
"""
import argparse
import json
import re
import sys

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def _entries(text):
    """The resolved list's entries, or ValueError when the text isn't the expected shape."""
    import yaml
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ValueError("resolved.yaml is not valid YAML")
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError("resolved.yaml is not a mapping with an entries list")
    if not all(isinstance(e, dict) for e in data["entries"]):
        raise ValueError("resolved.yaml has an entry that is not a mapping")
    return data["entries"]


def _images(entry):
    images = entry.get("images")
    if images is None:
        return []
    if not isinstance(images, list) or not all(isinstance(i, dict) for i in images):
        raise ValueError("catalog %s has an images list that is not a list of mappings" % entry.get("catalog"))
    return images


def _platform_images(entries, catalog, platform):
    """The catalog's images on that platform. It does not check how many there are."""
    matches = [e for e in entries if e.get("catalog") == catalog]
    if not matches:
        raise ValueError("catalog %s is not in the resolved list" % catalog)
    images = _images(matches[0])
    if not images:
        raise ValueError("catalog %s has no images" % catalog)
    on_platform = [i for i in images if i.get("platform") == platform]
    if not on_platform:
        raise ValueError("catalog %s has no image for platform %s" % (catalog, platform))
    return on_platform


def _check_digest(catalog, image):
    """The image's digest, once it is a full sha256."""
    digest = image.get("digest")
    # A pull by digest only proves anything if the digest is a full sha256.
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("catalog %s image %s has a digest that is not sha256 plus 64 hex characters"
                         % (catalog, image.get("ref")))
    return digest


def image_ref(entries, catalog, platform):
    """The one image of the catalog on that platform."""
    on_platform = _platform_images(entries, catalog, platform)
    if len(on_platform) > 1:
        raise ValueError("catalog %s has more than one image for platform %s: %s"
                         % (catalog, platform, ", ".join(str(i.get("ref")) for i in on_platform)))
    image = on_platform[0]
    return {"catalog": catalog, "ref": image.get("ref"), "digest": _check_digest(catalog, image)}


def _version_key(catalog, image):
    """The digit runs of the image's version as integers, so 10.9 sorts before 10.10."""
    version = image.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("catalog %s image %s has no version" % (catalog, image.get("ref")))
    runs = re.findall(r"[0-9]+", version)
    if not runs:
        raise ValueError("catalog %s image %s has a version with no digits: %s"
                         % (catalog, image.get("ref"), version))
    return tuple(int(r) for r in runs)


def bootc_pair(entries, catalog, platform):
    """The oldest and newest image of the catalog on that platform, for an upgrade test.

    Any image between them is ignored. Two images that sort the same, or share a digest, mean the
    pair would prove nothing, so they fail.
    """
    on_platform = _platform_images(entries, catalog, platform)
    if len(on_platform) < 2:
        raise ValueError("catalog %s has fewer than two images for platform %s" % (catalog, platform))
    keyed = [(_version_key(catalog, i), i) for i in on_platform]
    keyed.sort(key=lambda pair: pair[0])
    (older_key, older), (newer_key, newer) = keyed[0], keyed[-1]
    if older_key == newer_key:
        raise ValueError("catalog %s has two images with the same version: %s and %s"
                         % (catalog, older.get("ref"), newer.get("ref")))
    picked = []
    for image in (older, newer):
        picked.append({"ref": image.get("ref"), "version": image["version"],
                       "digest": _check_digest(catalog, image)})
    if picked[0]["digest"] == picked[1]["digest"]:
        raise ValueError("catalog %s images %s and %s have the same digest"
                         % (catalog, older.get("ref"), newer.get("ref")))
    return {"catalog": catalog, "older": picked[0], "newer": picked[1]}


def check_absent(entries, name):
    """Fail when a catalog or a store name is that name; otherwise give the name back.

    The registry names its repos by catalog id, so the catalog check is the one that can fail for a
    valid name. The store name check stays for an image that is stored under another name.
    """
    for entry in entries:
        images = _images(entry)
        if images and entry.get("catalog") == name:
            raise ValueError("catalog %s carries images, so %s is not absent" % (name, name))
        for image in images:
            store = image.get("store")
            if isinstance(store, dict) and store.get("name") == name:
                raise ValueError("catalog %s carries an image named %s, so it is not absent"
                                 % (entry.get("catalog"), name))
    return name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("image-ref")
    p.add_argument("--catalog", required=True)
    p.add_argument("--platform", required=True)
    p = sub.add_parser("bootc-pair")
    p.add_argument("--catalog", required=True)
    p.add_argument("--platform", required=True)
    p = sub.add_parser("absent-ref")
    p.add_argument("--name", required=True)
    args = ap.parse_args(argv)
    try:
        entries = _entries(sys.stdin.read())
        if args.cmd == "image-ref":
            print(json.dumps(image_ref(entries, args.catalog, args.platform)))
        elif args.cmd == "bootc-pair":
            print(json.dumps(bootc_pair(entries, args.catalog, args.platform)))
        else:
            print(check_absent(entries, args.name))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
