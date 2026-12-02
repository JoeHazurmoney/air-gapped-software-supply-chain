"""Tests for bin/resolve.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The catalog is fixtures/catalog: cut-down copies of the target A entries. Most tests build the
approved index in memory (`Index` of `Item`s), because each case needs only a few items. The ocp
test loads the P1-F5-S2 fixture from test_approved_index through git, as that module does.
"""
import copy
import dataclasses
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import lockfile  # noqa: E402
import resolve  # noqa: E402
from approved_index import Index, Item  # noqa: E402
import test_approved_index as tai  # noqa: E402

CATALOG = resolve.load_catalog(os.path.join(HERE, "fixtures", "catalog"))
RUNNER, APPSTREAM, IMAGE = "gitlab-runner-rpm", "almalinux-10-appstream", "gitlab-runner-image"
BOOTC, ANSIBLE, OCP = "almalinux-bootc-10.3", "ansible-community-general", "ocp-operators"
IMAGE_INDEX = "sha256:d10e5671b9ab568128103a52337504e5a20ca1fa7b3978431bb4395590e5e2cf"
OCP_INDEX = "sha256:3fe5bd1af7d48416025234ad02f549b0e16e68032aa08d6a631cbbb1ee6662c3"
ANSIBLE_SHA = "816291784a3369a888119a6a5d00593beec44d919605ac6553b0a54274470beb"
ANSIBLE_FILE = "community-general-14.0.1.tar.gz"
KEY = "9f" * 32
EARLY, LATE = "2026-11-20T10:05:00Z", "2026-11-21T10:05:00Z"
NGINX_OLD = "nginx-2:1.26.3-16.el10_3.1.alma.3.x86_64"
NGINX_NEW = "nginx-2:1.26.3-16.el10_3.3.alma.1.x86_64"


def sha_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


def rpm_file_name(nevra):
    name, _, version, release, arch = resolve.parse_nevra(nevra)
    return "%s-%s-%s.%s.rpm" % (name, version, release, arch)


def item(kind, cid, value, name, approved, sha, product="p", promoted=EARLY, platform=None, gpg=None):
    return Item(
        sha256=sha, kind=kind, product_id=product, approved=approved,
        record={"path": "records/sha256/%s/drop-1.%s.json" % (sha, sha[:16]), "sha256": "11" * 32},
        vetting={"drop": "drop-20261120-1", "record_path": "x.json", "commit": "0" * 40},
        decision={}, approval={}, promoted_at=promoted, pipeline={}, seen=[], size=100 + len(name),
        name=name, platform=platform, gpg_key=gpg, catalog_entry=cid, catalog_value=value)


def file_item(cid, name, value=None, sha=None, **kw):
    sha = sha or sha_of(name)
    return item("file", cid, value, name, {"repository": "approved-raw", "path": "sha256/%s/%s" % (sha, name)},
                sha, **kw)


def rpm_item(cid, nevra, **kw):
    gpg = {"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY}
    return file_item(cid, rpm_file_name(nevra), value=nevra, gpg=gpg, **kw)


def image_item(cid, ref, platform, index_digest, **kw):
    sha = kw.pop("sha", None) or sha_of("%s %s %s" % (ref, platform, index_digest))
    approved = {"repository": "approved-docker", "ref": cid, "tag": sha[:16]}
    return item("image", cid, index_digest, "%s:%s" % (cid, sha[:16]), approved, sha, platform=platform, **kw)


def ocp_item(cid, value, sha, namespace="ocp/0123456789ab", **kw):
    approved = {"repository": "approved-docker", "namespace": namespace, "set_json": namespace + "/set.json"}
    return item("ocp-archive", cid, value, namespace, approved, sha, **kw)


def index_of(*items):
    return Index("7" * 40, list(items), None)


def rpm_items(cid, nevras, **kw):
    return [rpm_item(cid, n, **kw) for n in nevras]


def packages(cid):
    return list(CATALOG[cid]["source"]["packages"])


def catalog_with(**entries):
    """The fixture catalog, with some entries replaced by edited copies. Keys are ids with _ for -."""
    out = copy.deepcopy(CATALOG)
    for cid, entry in entries.items():
        out[cid.replace("_", "-")] = entry
    return out


def pinned(cid, pin):
    return {"catalog": cid, "pinned": pin}


def channel(cid, **keys):
    return {"catalog": cid, "channel": keys}


def runner_with_19_7():
    entry = copy.deepcopy(CATALOG[RUNNER])
    entry["source"]["packages"] += ["gitlab-runner-19.7.0-1.x86_64", "gitlab-runner-helper-images-19.7.0-1.noarch"]
    return entry


def appstream_without(*nevras):
    entry = copy.deepcopy(CATALOG[APPSTREAM])
    entry["source"]["packages"] = [p for p in entry["source"]["packages"] if p not in nevras]
    return entry


class UnitTests(unittest.TestCase):
    def test_catalog_loads_the_fixture_entries(self):
        self.assertEqual(sorted(CATALOG), sorted([
            RUNNER, APPSTREAM, IMAGE, BOOTC, ANSIBLE, OCP, "almalinux-10-baseos-snapshot"]))

    def test_sha256_is_set_only_for_raw_files(self):
        for cid, me in ((RUNNER, pinned(RUNNER, "19.6.1")), (IMAGE, pinned(IMAGE, "v19.6.1")),
                        (APPSTREAM, channel(APPSTREAM, arch="x86_64"))):
            for unit in resolve.units(CATALOG[cid], me):
                self.assertIsNone(unit.sha256, unit)
        (raw,) = resolve.units(CATALOG[ANSIBLE], pinned(ANSIBLE, "14.0.1"))
        self.assertEqual((raw.kind, raw.key, raw.version, raw.sha256), ("raw", ANSIBLE_FILE, "14.0.1", ANSIBLE_SHA))

    def test_image_unit_holds_the_catalog_index_digest(self):
        (unit,) = resolve.units(CATALOG[IMAGE], pinned(IMAGE, "v19.6.1"))
        self.assertEqual((unit.kind, unit.key, unit.index_digest), ("image", ("v19.6.1", "linux/amd64"), IMAGE_INDEX))

    def test_ocp_value_follows_check_ocp(self):
        entry = copy.deepcopy(CATALOG[OCP])
        self.assertEqual(resolve.ocp_value(entry), "file-integrity-operator@1.5.0")
        # Sorted, unique, a leading v stripped.
        entry["source"]["operators"]["packages"] = [
            {"name": "web-terminal", "channel": "fast", "version": "v1.11.0"},
            {"name": "3scale-operator", "channel": "threescale-2.15", "version": "0.12.1"},
            {"name": "3scale-operator", "channel": "other", "version": "0.12.1"}]
        self.assertEqual(resolve.ocp_value(entry), "3scale-operator@0.12.1, web-terminal@1.11.0")
        # With no pinned package, the additional images' digests.
        entry["source"]["operators"]["packages"] = []
        self.assertEqual(resolve.ocp_value(entry), "sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753")
        entry["source"]["additional_images"] = []
        self.assertEqual(resolve.ocp_value(entry), "")
        (unit,) = resolve.units(CATALOG[OCP], pinned(OCP, OCP_INDEX))
        self.assertEqual((unit.kind, unit.key, unit.index_digest), ("ocp", OCP_INDEX, "file-integrity-operator@1.5.0"))


class ResolveEntryTests(unittest.TestCase):
    def test_pinned_rpm_locks_both_runner_packages(self):
        idx = index_of(*rpm_items(RUNNER, packages(RUNNER)))
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, idx)
        self.assertIsNone(res.error, res.message)
        self.assertEqual((res.state, res.waiting), ("current", []))
        entry = res.entry
        self.assertEqual((entry["catalog"], entry["ecosystem"], entry["mode"], entry["pinned"], entry["state"]),
                         (RUNNER, "rpm", "pinned", "19.6.1", "current"))
        self.assertNotIn("channel", entry)
        names = [f["name"] for f in entry["files"]]
        self.assertEqual(names, ["gitlab-runner-19.6.1-1.x86_64.rpm", "gitlab-runner-helper-images-19.6.1-1.noarch.rpm"])
        first = entry["files"][0]
        want = idx.by_name(RUNNER, first["name"])[0]
        self.assertEqual((first["sha256"], first["size"], first["version"]), (want.sha256, want.size, "19.6.1-1"))
        self.assertEqual(first["store"], {"repo": "approved-raw", "path": want.approved["path"]})
        self.assertEqual((first["drop"], first["record"]), ("drop-20261120-1", want.record["path"]))
        self.assertEqual(entry["gpg_key"], {"sha256": KEY, "store": {
            "repo": "approved-raw", "path": "sha256/%s/gpg-key.asc" % KEY}})

    def test_rpm_version_keeps_the_epoch(self):
        idx = index_of(*rpm_items(APPSTREAM, packages(APPSTREAM)))
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG, idx)
        by_name = {f["name"]: f["version"] for f in res.entry["files"]}
        self.assertEqual(by_name["nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm"], "2:1.26.3-16.el10_3.3.alma.1")
        self.assertEqual(by_name["almalinux-logos-httpd-100.4-1.el10_2.noarch.rpm"], "100.4-1.el10_2")

    def test_channel_rpm_filters_arch(self):
        entry = copy.deepcopy(CATALOG[APPSTREAM])
        entry["source"]["packages"].append("nginx-2:1.26.3-16.el10_3.3.alma.1.aarch64")
        idx = index_of(*rpm_items(APPSTREAM, packages(APPSTREAM)))  # the aarch64 build is not in the index
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64", errata=["security"]),
                                    catalog_with(almalinux_10_appstream=entry), idx)
        self.assertIsNone(res.error, res.message)
        names = [f["name"] for f in res.entry["files"]]
        self.assertFalse([n for n in names if "aarch64" in n])
        self.assertIn("nginx-filesystem-1.26.3-16.el10_3.3.alma.1.noarch.rpm", names)
        self.assertEqual(len(names), 5)
        self.assertEqual(res.entry["channel"], {"arch": "x86_64", "errata": ["security"]})
        self.assertNotIn("pinned", res.entry)

    def main_entry_with_old_nginx_only(self):
        old = appstream_without(NGINX_NEW, "nginx-filesystem-2:1.26.3-16.el10_3.3.alma.1.noarch")
        idx = index_of(*rpm_items(APPSTREAM, old["source"]["packages"]))
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), catalog_with(almalinux_10_appstream=old), idx)
        self.assertIsNone(res.error, res.message)
        return res.entry, idx

    def test_channel_holds_when_one_unit_waits(self):
        main, idx = self.main_entry_with_old_nginx_only()
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG, idx, main)
        self.assertIsNone(res.error, res.message)
        self.assertEqual(res.state, "held")
        self.assertEqual(res.waiting, ["nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm",
                                       "nginx-filesystem-1.26.3-16.el10_3.3.alma.1.noarch.rpm"])
        self.assertEqual((res.entry["state"], res.entry["waiting"]), ("held", res.waiting))
        # Only state and waiting differ from main's entry.
        self.assertTrue(lockfile.entries_equal(res.entry, main, ignore=("waiting", "state")))
        self.assertEqual(main["state"], "current")
        self.assertNotIn("waiting", main)

    def test_hold_needs_a_main_entry_for_the_same_channel(self):
        main, idx = self.main_entry_with_old_nginx_only()
        res = resolve.resolve_entry(channel(APPSTREAM, arch="aarch64"), CATALOG, idx, main)
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_channel_first_time_partial_fails(self):
        idx = index_of(*rpm_items(APPSTREAM, [p for p in packages(APPSTREAM) if p != NGINX_NEW]))
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG, idx, None)
        self.assertEqual((res.error, res.entry), ("NO_APPROVED_CONTENT", None))
        self.assertIn("nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm", res.message)

    def test_nothing_approved_fails(self):
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, index_of(), None)
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_pinned_entry_holds_at_main_when_a_unit_waits(self):
        full = index_of(*rpm_items(RUNNER, packages(RUNNER)))
        main = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, full).entry
        part = index_of(rpm_item(RUNNER, "gitlab-runner-19.6.1-1.x86_64"))
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, part, main)
        self.assertEqual((res.state, res.waiting), ("held", ["gitlab-runner-helper-images-19.6.1-1.noarch.rpm"]))
        # A main entry for another pin says nothing about this manifest, so it can't be held.
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), catalog_with(gitlab_runner_rpm=runner_with_19_7()),
                                    part, dict(main, pinned="19.5.0"))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_unknown_catalog_id_and_pin_not_carried(self):
        res = resolve.resolve_entry(pinned("no-such-entry", "1"), CATALOG, index_of())
        self.assertEqual(res.error, "NOT_RESOLVED")
        res = resolve.resolve_entry(pinned(RUNNER, "18.0.0"), CATALOG, index_of())
        self.assertEqual(res.error, "NOT_RESOLVED")

    def test_metadata_newest_is_locked_and_never_waits(self):
        base = rpm_items(APPSTREAM, packages(APPSTREAM))
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG, index_of(*base))
        self.assertNotIn("metadata", res.entry)
        old = file_item(APPSTREAM, "aaaa-updateinfo.xml.gz", promoted=EARLY)
        new = file_item(APPSTREAM, "bbbb-updateinfo.xml.zst", promoted=LATE)
        modules = file_item(APPSTREAM, "cccc-modules.yaml.gz", promoted=EARLY)
        other = file_item("another-entry", "dddd-updateinfo.xml.gz", promoted=LATE)
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG,
                                    index_of(*base, old, new, modules, other))
        # lockfile.dump puts them in order, so the resolver's own order is not checked.
        got = sorted((m["type"], m["name"], m["sha256"]) for m in res.entry["metadata"])
        self.assertEqual(got, [("modules", "cccc-modules.yaml.gz", modules.sha256),
                               ("updateinfo", "bbbb-updateinfo.xml.zst", new.sha256)])

    def test_image_joined_by_catalog_match(self):
        img = image_item(IMAGE, IMAGE, "linux/amd64", IMAGE_INDEX)
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(img))
        self.assertIsNone(res.error, res.message)
        (row,) = res.entry["images"]
        self.assertEqual(row["ref"], "v19.6.1")
        self.assertEqual(row["version"], "v19.6.1")
        self.assertEqual(row["platform"], "linux/amd64")
        self.assertEqual(row["digest"], "sha256:" + img.sha256)
        self.assertNotIn("sha256", row)
        self.assertEqual(row["size"], img.size)
        self.assertEqual(row["store"], {"repo": "approved-docker", "name": IMAGE, "tag": img.sha256[:16]})
        # The same item with another index digest in its record is not this catalog pin.
        wrong = dataclasses.replace(img, catalog_value="sha256:" + "5" * 64)
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(wrong))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")
        # Another platform is not the wanted one.
        arm = dataclasses.replace(img, platform="linux/arm64")
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(arm))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_image_other_catalog_entry_not_matched(self):
        img = image_item(IMAGE, IMAGE, "linux/amd64", IMAGE_INDEX)
        elsewhere = dataclasses.replace(img, catalog_entry="some-other-entry")
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(elsewhere))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_null_catalog_match_not_approved(self):
        img = image_item(IMAGE, IMAGE, "linux/amd64", IMAGE_INDEX)
        main = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(img)).entry
        unknown = dataclasses.replace(img, catalog_entry=None, catalog_value=None)
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(unknown), main)
        self.assertEqual((res.state, res.waiting), ("held", ["v19.6.1 (linux/amd64)"]))
        res = resolve.resolve_entry(pinned(IMAGE, "v19.6.1"), CATALOG, index_of(unknown))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")
        # The same for a file.
        raw = file_item(ANSIBLE, ANSIBLE_FILE, sha=ANSIBLE_SHA)
        res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG,
                                    index_of(dataclasses.replace(raw, catalog_entry=None)))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_raw_sha_must_match_catalog(self):
        bad = file_item(ANSIBLE, ANSIBLE_FILE, sha="ab" * 32)
        res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG, index_of(bad))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")
        good = file_item(ANSIBLE, ANSIBLE_FILE, sha=ANSIBLE_SHA)
        res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG, index_of(bad, good))
        self.assertIsNone(res.error, res.message)
        (row,) = res.entry["files"]
        self.assertEqual((row["name"], row["version"], row["sha256"]), (ANSIBLE_FILE, "14.0.1", ANSIBLE_SHA))
        self.assertNotIn("gpg_key", res.entry)

    def test_sha256_match_before_name(self):
        # S1 records the same bytes under a second name only in `seen`. The catalog pins the hash.
        renamed = file_item(ANSIBLE, "community.general-14.0.1.tar.gz", sha=ANSIBLE_SHA)
        res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG, index_of(renamed))
        self.assertIsNone(res.error, res.message)
        (row,) = res.entry["files"]
        self.assertEqual((row["name"], row["sha256"]), (ANSIBLE_FILE, ANSIBLE_SHA))
        self.assertTrue(row["store"]["path"].endswith("/community.general-14.0.1.tar.gz"))
        # The hash must belong to this catalog entry.
        other = dataclasses.replace(renamed, catalog_entry="another-entry")
        res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG, index_of(other))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_product_id_none_file_matches_by_name_and_sha(self):
        raw = file_item(ANSIBLE, ANSIBLE_FILE, sha=ANSIBLE_SHA, product=None)
        self.assertIsNone(resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), CATALOG, index_of(raw)).error)
        by_name = file_item(RUNNER, "gitlab-runner-19.6.1-1.x86_64.rpm", value="x", product=None,
                            gpg={"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY})
        rest = rpm_item(RUNNER, "gitlab-runner-helper-images-19.6.1-1.noarch", product=None)
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, index_of(by_name, rest))
        self.assertIsNone(res.error, res.message)
        self.assertEqual(len(res.entry["files"]), 2)

    def test_same_name_newest_wins(self):
        # A raw file with no catalog sha256 has no version in the index, so the later
        # promotion wins. (An RPM is different: see test_same_nevra_different_bytes_is_ambiguous.)
        entry = copy.deepcopy(CATALOG[ANSIBLE])
        del entry["verification"]["sha256"]
        cat = catalog_with(ansible_community_general=entry)
        older = file_item(ANSIBLE, ANSIBLE_FILE, sha="a1" * 32, promoted=EARLY)
        newer = file_item(ANSIBLE, ANSIBLE_FILE, sha="b2" * 32, promoted=LATE)
        for items in ((older, newer), (newer, older)):
            res = resolve.resolve_entry(pinned(ANSIBLE, "14.0.1"), cat, index_of(*items))
            self.assertIsNone(res.error, res.message)
            self.assertEqual(res.entry["files"][0]["sha256"], "b2" * 32)
        # Metadata has no version either.
        base = rpm_items(APPSTREAM, packages(APPSTREAM))
        old_meta = file_item(APPSTREAM, "aaaa-updateinfo.xml.gz", promoted=EARLY)
        new_meta = file_item(APPSTREAM, "bbbb-updateinfo.xml.gz", promoted=LATE)
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"), CATALOG, index_of(*base, new_meta, old_meta))
        self.assertEqual([m["sha256"] for m in res.entry["metadata"]], [new_meta.sha256])

    def test_same_nevra_different_bytes_is_ambiguous(self):
        # The NEVRA is the version. A rebuild with the same NEVRA is the same version twice,
        # even when one build was promoted later.
        name = rpm_file_name("gitlab-runner-19.6.1-1.x86_64")
        gpg = {"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY}
        older = file_item(RUNNER, name, value="gitlab-runner-19.6.1-1.x86_64", sha="a1" * 32, promoted=EARLY, gpg=gpg)
        newer = file_item(RUNNER, name, value="gitlab-runner-19.6.1-1.x86_64", sha="b2" * 32, promoted=LATE, gpg=gpg)
        rest = rpm_item(RUNNER, "gitlab-runner-helper-images-19.6.1-1.noarch")
        for items in ((older, newer, rest), (newer, older, rest)):
            res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, index_of(*items))
            self.assertEqual((res.error, res.entry), ("AMBIGUOUS", None))

    def test_same_name_same_version_is_ambiguous(self):
        name = rpm_file_name("gitlab-runner-19.6.1-1.x86_64")
        gpg = {"path": "sha256/%s/gpg-key.asc" % KEY, "sha256": KEY}
        one = file_item(RUNNER, name, sha="a1" * 32, promoted=EARLY, gpg=gpg)
        two = file_item(RUNNER, name, sha="b2" * 32, promoted=EARLY, gpg=gpg)
        rest = rpm_item(RUNNER, "gitlab-runner-helper-images-19.6.1-1.noarch")
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, index_of(one, two, rest))
        self.assertEqual((res.error, res.entry), ("AMBIGUOUS", None))

    def test_two_keys_in_one_entry_is_ambiguous(self):
        a = rpm_item(RUNNER, "gitlab-runner-19.6.1-1.x86_64")
        b = dataclasses.replace(rpm_item(RUNNER, "gitlab-runner-helper-images-19.6.1-1.noarch"),
                                gpg_key={"path": "sha256/ee/k.asc", "sha256": "ee" * 32})
        res = resolve.resolve_entry(pinned(RUNNER, "19.6.1"), CATALOG, index_of(a, b))
        self.assertEqual(res.error, "AMBIGUOUS")

    def test_unknown_channel_key_fails(self):
        res = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64", colour="red"), CATALOG, index_of())
        self.assertEqual(res.error, "UNKNOWN_CHANNEL_KEY")
        self.assertIn("colour", res.message)

    def test_stream_mismatch_fails(self):
        entry = copy.deepcopy(CATALOG[BOOTC])
        entry["source"]["images"].append("quay.io/almalinuxorg/almalinux-bootc:10.4-20261117@sha256:" + "4" * 64)
        cat = catalog_with(**{"almalinux_bootc-10.3": entry})
        res = resolve.resolve_entry(channel(BOOTC, stream="10.4", platform="linux/amd64"), cat, index_of())
        self.assertEqual(res.error, "CHANNEL_MISMATCH")
        # With the right stream, a 10.4 tag is not a unit of this entry.
        got = resolve.units(entry, channel(BOOTC, stream="10.3", platform="linux/amd64"))
        self.assertEqual([u.key for u in got], [("10.3-20261117", "linux/amd64"), ("10.3-20261121", "linux/amd64")])
        # An entry with no stream suffix has nothing a stream could equal.
        res = resolve.resolve_entry(channel(IMAGE, stream="19"), CATALOG, index_of())
        self.assertEqual(res.error, "CHANNEL_MISMATCH")

    def test_channel_image_locks_each_tag(self):
        digests = {u.key[0]: u.index_digest for u in resolve.units(CATALOG[BOOTC], channel(BOOTC, stream="10.3"))}
        idx = index_of(*[image_item(BOOTC, BOOTC, "linux/amd64", d) for d in digests.values()])
        res = resolve.resolve_entry(channel(BOOTC, stream="10.3", platform="linux/amd64"), CATALOG, idx)
        self.assertIsNone(res.error, res.message)
        self.assertEqual([i["ref"] for i in res.entry["images"]], sorted(digests))

    def test_whole_repo_entry_unsupported(self):
        res = resolve.resolve_entry(channel("almalinux-10-baseos-snapshot", arch="x86_64"), CATALOG, index_of())
        self.assertEqual(res.error, "UNSUPPORTED_ENTRY")
        with self.assertRaises(resolve.ResolveError) as cm:
            resolve.units(CATALOG["almalinux-10-baseos-snapshot"], channel("almalinux-10-baseos-snapshot"))
        self.assertEqual(cm.exception.code, "UNSUPPORTED_ENTRY")


class PinTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalog_with(gitlab_runner_rpm=runner_with_19_7())

    def all_runner(self, *versions):
        return [rpm_item(RUNNER, n) for v in versions for n in (
            "gitlab-runner-%s-1.x86_64" % v, "gitlab-runner-helper-images-%s-1.noarch" % v)]

    def manifest(self, pin="19.6.1"):
        return {"system": "target-a", "entries": [pinned(RUNNER, pin)]}

    META = {"manifest_sha256": "3f" * 32, "catalog_commit": "9a" * 20}

    def test_pin_moves_to_newest_fully_approved(self):
        idx = index_of(*self.all_runner("19.6.1", "19.7.0"))
        res = resolve.resolve(self.manifest(), self.cat, idx, None, self.META)
        self.assertEqual(res.errors, {})
        self.assertEqual(res.pin_moves, {RUNNER: ("19.6.1", "19.7.0")})
        self.assertEqual(res.newer, {})
        # The lock is for the manifest as given. The caller edits the pin and resolves again.
        self.assertEqual(res.lock["entries"][0]["pinned"], "19.6.1")

    def test_pin_waits_for_partial_version(self):
        items = self.all_runner("19.6.1") + [rpm_item(RUNNER, "gitlab-runner-19.7.0-1.x86_64")]
        res = resolve.resolve(self.manifest(), self.cat, index_of(*items), None, self.META)
        self.assertEqual(res.pin_moves, {})
        self.assertEqual(res.newer, {RUNNER: ["19.7.0"]})

    def test_pin_waits_for_held_requires(self):
        old = appstream_without(NGINX_NEW, "nginx-filesystem-2:1.26.3-16.el10_3.3.alma.1.noarch")
        idx_old = index_of(*rpm_items(APPSTREAM, old["source"]["packages"]))
        main = resolve.resolve_entry(channel(APPSTREAM, arch="x86_64"),
                                     catalog_with(almalinux_10_appstream=old), idx_old).entry
        cat = dict(self.cat)
        manifest = {"system": "target-a", "entries": [channel(APPSTREAM, arch="x86_64"), pinned(RUNNER, "19.6.1")]}
        idx = index_of(*rpm_items(APPSTREAM, old["source"]["packages"]), *self.all_runner("19.6.1", "19.7.0"))
        res = resolve.resolve(manifest, cat, idx, {"entries": [main]}, self.META)
        self.assertEqual(res.held, [APPSTREAM])
        self.assertEqual(res.pin_moves, {})
        # With nothing held, the same index moves the pin.
        self.assertEqual(resolve.propose_pin(pinned(RUNNER, "19.6.1"), cat, idx, set()), "19.7.0")
        self.assertIsNone(resolve.propose_pin(pinned(RUNNER, "19.6.1"), cat, idx, {APPSTREAM}))

    def test_pin_takes_the_newest_approved_not_the_newest(self):
        cat = copy.deepcopy(self.cat)
        cat[RUNNER]["source"]["packages"] += ["gitlab-runner-19.8.0-1.x86_64", "gitlab-runner-helper-images-19.8.0-1.noarch"]
        idx = index_of(*self.all_runner("19.6.1", "19.7.0"))
        res = resolve.resolve(self.manifest(), cat, idx, None, self.META)
        self.assertEqual(res.pin_moves, {RUNNER: ("19.6.1", "19.7.0")})
        self.assertEqual(res.newer, {RUNNER: ["19.8.0"]})

    def test_pin_with_release_keeps_that_form(self):
        idx = index_of(*self.all_runner("19.6.1", "19.7.0"))
        self.assertEqual(resolve.propose_pin(pinned(RUNNER, "19.6.1-1"), self.cat, idx, set()), "19.7.0-1")

    def test_channel_entry_has_no_pin_to_move(self):
        idx = index_of(*rpm_items(APPSTREAM, packages(APPSTREAM)))
        self.assertIsNone(resolve.propose_pin(channel(APPSTREAM, arch="x86_64"), self.cat, idx, set()))
        self.assertEqual(resolve.newer_unapproved(channel(APPSTREAM, arch="x86_64"), self.cat, idx), [])

    def test_digest_pin_moves_to_catalog_digest(self):
        # The catalog moved on. The old digest is not carried, so the pin must follow it.
        old = "sha256:" + "a" * 64
        idx = index_of(image_item(IMAGE, IMAGE, "linux/amd64", IMAGE_INDEX))
        self.assertEqual(resolve.propose_pin(pinned(IMAGE, old), CATALOG, idx, set()), IMAGE_INDEX)
        self.assertIsNone(resolve.propose_pin(pinned(IMAGE, IMAGE_INDEX), CATALOG, idx, set()))
        # Not approved yet: no move, and it is listed.
        self.assertIsNone(resolve.propose_pin(pinned(IMAGE, old), CATALOG, index_of(), set()))
        self.assertEqual(resolve.newer_unapproved(pinned(IMAGE, old), CATALOG, index_of()), [IMAGE_INDEX])
        # OpenShift: the pin moves to the index digest, when the set for it is approved.
        value = resolve.ocp_value(CATALOG[OCP])
        archives = index_of(ocp_item(OCP, value, "d4" * 32), ocp_item(OCP, value, "e5" * 32))
        self.assertEqual(resolve.propose_pin(pinned(OCP, old), CATALOG, archives, set()), OCP_INDEX)
        self.assertIsNone(resolve.propose_pin(pinned(OCP, old), CATALOG, index_of(), set()))

    def test_tag_pin_keeps_tag_form(self):
        entry = copy.deepcopy(CATALOG[IMAGE])
        new_index = "sha256:" + "7" * 64
        entry["source"]["images"].append("docker.io/gitlab/gitlab-runner:v19.7.0@" + new_index)
        cat = catalog_with(gitlab_runner_image=entry)
        idx = index_of(image_item(IMAGE, IMAGE, "linux/amd64", IMAGE_INDEX),
                       image_item(IMAGE, IMAGE, "linux/amd64", new_index))
        self.assertEqual(resolve.propose_pin(pinned(IMAGE, "v19.6.1"), cat, idx, set()), "v19.7.0")
        res = resolve.resolve({"system": "s", "entries": [pinned(IMAGE, "v19.6.1")]}, cat, idx, None, self.META)
        self.assertEqual(res.pin_moves, {IMAGE: ("v19.6.1", "v19.7.0")})

    def test_raw_pin_moves_and_keeps_its_form(self):
        entry = copy.deepcopy(CATALOG[ANSIBLE])
        new_sha = "cd" * 32
        entry["source"]["url"] = entry["source"]["url"].replace("14.0.1", "14.1.0")
        entry["verification"]["sha256"] = new_sha
        cat = catalog_with(ansible_community_general=entry)
        idx = index_of(file_item(ANSIBLE, "community-general-14.1.0.tar.gz", sha=new_sha))
        self.assertEqual(resolve.propose_pin(pinned(ANSIBLE, "14.0.1"), cat, idx, set()), "14.1.0")
        self.assertEqual(resolve.propose_pin(pinned(ANSIBLE, "v14.0.1"), cat, idx, set()), "v14.1.0")
        self.assertIsNone(resolve.propose_pin(pinned(ANSIBLE, "14.1.0"), cat, idx, set()))


class WholeManifestTests(unittest.TestCase):
    META = {"manifest_sha256": "3f" * 32, "catalog_commit": "9a" * 20}

    def setUp(self):
        self.manifest = {"system": "target-a", "entries": [
            pinned(RUNNER, "19.6.1"), pinned(ANSIBLE, "14.0.1"), channel(APPSTREAM, arch="x86_64")]}
        self.items = (rpm_items(RUNNER, packages(RUNNER)) + rpm_items(APPSTREAM, packages(APPSTREAM))
                      + [file_item(ANSIBLE, ANSIBLE_FILE, sha=ANSIBLE_SHA)])

    def test_same_inputs_same_bytes(self):
        first = resolve.resolve(self.manifest, CATALOG, index_of(*self.items), None, self.META)
        # A second run with the items in the other order, and the catalog loaded again.
        again = resolve.load_catalog(os.path.join(HERE, "fixtures", "catalog"))
        second = resolve.resolve(copy.deepcopy(self.manifest), again, index_of(*reversed(self.items)), None, self.META)
        self.assertEqual(first.errors, {})
        self.assertEqual([e["catalog"] for e in first.lock["entries"]], [RUNNER, ANSIBLE, APPSTREAM])
        self.assertEqual(lockfile.dump(first.lock), lockfile.dump(second.lock))
        # The lock is what lockfile reads back.
        back = lockfile.load(lockfile.dump(first.lock))
        self.assertEqual(back["approved_index_commit"], "7" * 40)
        self.assertEqual((back["system"], back["manifest_sha256"]), ("target-a", "3f" * 32))

    def test_absent_catalog_entry_not_locked(self):
        res = resolve.resolve(self.manifest, CATALOG, index_of(*self.items), None, self.META)
        self.assertGreater(len(CATALOG), len(res.lock["entries"]))
        self.assertEqual({e["catalog"] for e in res.lock["entries"]}, {RUNNER, ANSIBLE, APPSTREAM})
        self.assertNotIn(IMAGE, lockfile.dump(res.lock))

    def test_a_failed_entry_is_reported_and_the_others_still_lock(self):
        res = resolve.resolve(self.manifest, CATALOG, index_of(*self.items[:2]), None, self.META)
        self.assertEqual(set(res.errors), {ANSIBLE, APPSTREAM})
        self.assertEqual(set(res.errors.values()), {"NO_APPROVED_CONTENT"})
        self.assertEqual([e["catalog"] for e in res.lock["entries"]], [RUNNER])
        self.assertIn(ANSIBLE, res.messages)

    def test_held_entries_come_from_main(self):
        first = resolve.resolve(self.manifest, CATALOG, index_of(*self.items), None, self.META)
        res = resolve.resolve(self.manifest, CATALOG, index_of(*self.items[:2]), first.lock, self.META)
        self.assertEqual(res.errors, {})
        self.assertEqual(res.held, [ANSIBLE, APPSTREAM])
        states = {e["catalog"]: e["state"] for e in res.lock["entries"]}
        self.assertEqual(states, {RUNNER: "current", ANSIBLE: "held", APPSTREAM: "held"})

    def test_duplicate_manifest_entry_fails(self):
        self.manifest["entries"].append(pinned(RUNNER, "19.6.1"))
        res = resolve.resolve(self.manifest, CATALOG, index_of(*self.items), None, self.META)
        self.assertEqual(res.errors, {RUNNER: "NOT_RESOLVED"})


class OcpFixtureTests(tai.IndexCase):
    """Build the ocp units against the P1-F5-S2 fixture.

    The fixture's archives are in the form P1-F5-S2 specifies. S2 isn't built, so this can't run
    on live data until it ships.
    """

    def entry(self, packages):
        entry = copy.deepcopy(CATALOG[OCP])
        entry["id"] = "openshift-mirror"  # the id in the fixture records' catalog_match
        entry["source"]["operators"]["packages"] = packages
        return entry

    def resolve_with(self, entry):
        cat = {entry["id"]: entry}
        return resolve.resolve_entry(pinned(entry["id"], OCP_INDEX), cat, self.load())

    def test_ocp_units_against_s2_fixture(self):
        entry = self.entry([{"name": "web-terminal", "channel": "fast", "version": "v1.11.0"},
                            {"name": "3scale-operator", "channel": "threescale-2.15", "version": "0.12.1"}])
        res = self.resolve_with(entry)
        self.assertIsNone(res.error, res.message)
        block = res.entry["ocp"]
        self.assertEqual((res.entry["mode"], res.entry["pinned"], res.entry["ecosystem"]), ("pinned", OCP_INDEX, "ocp"))
        self.assertEqual(block["index_digest"], OCP_INDEX)
        self.assertEqual(block["packages"], ["3scale-operator@0.12.1", "web-terminal@1.11.0"])
        self.assertEqual(block["set_json"], {"repo": "approved-raw", "path": "ocp/0123456789ab/set.json"})
        # One set, so every archive is locked. They are sorted, whatever order the index had.
        self.assertEqual([a["sha256"] for a in block["archives"]], [tai.OCP1, tai.OCP2])
        self.assertEqual(block["archives"][0]["size"], 4000000)
        self.assertEqual(block["additional_images"], [
            "sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753"])
        self.assertEqual(lockfile.dump({"entries": [res.entry]}), lockfile.dump({"entries": [res.entry]}))

    def test_ocp_set_for_other_pins_is_not_approved(self):
        res = self.resolve_with(self.entry([{"name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"}]))
        self.assertEqual(res.error, "NO_APPROVED_CONTENT")

    def test_two_sets_of_one_pin_newest_wins_and_a_tie_is_ambiguous(self):
        entry = self.entry([{"name": "web-terminal", "channel": "fast", "version": "v1.11.0"},
                            {"name": "3scale-operator", "channel": "threescale-2.15", "version": "0.12.1"}])
        index = self.load()
        value = resolve.ocp_value(entry)
        second = ocp_item("openshift-mirror", value, "f6" * 32, namespace="ocp/aaaaaaaaaaaa", promoted=LATE)
        both = Index(index.commit, [index.by_sha256(tai.OCP1), index.by_sha256(tai.OCP2), second], None)
        res = resolve.resolve_entry(pinned("openshift-mirror", OCP_INDEX), {"openshift-mirror": entry}, both)
        self.assertEqual(res.entry["ocp"]["set_json"]["path"], "ocp/aaaaaaaaaaaa/set.json")
        self.assertEqual([a["sha256"] for a in res.entry["ocp"]["archives"]], ["f6" * 32])
        tied = dataclasses.replace(second, promoted_at=index.by_sha256(tai.OCP1).promoted_at)
        both = Index(index.commit, [index.by_sha256(tai.OCP1), index.by_sha256(tai.OCP2), tied], None)
        res = resolve.resolve_entry(pinned("openshift-mirror", OCP_INDEX), {"openshift-mirror": entry}, both)
        self.assertEqual(res.error, "AMBIGUOUS")


if __name__ == "__main__":
    unittest.main()
