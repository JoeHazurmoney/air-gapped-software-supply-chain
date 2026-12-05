"""Tests for bin/updateinfo.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The fixture `fixtures/bundle/updateinfo.xml` holds three whole advisories cut from the real
AlmaLinux 10 AppStream file: ALSA-2026:100482 (gstreamer), ALSA-2026:100696 (qt6-qt3d) and
ALSA-2026:100744 (nginx, Critical). All three are type `security`. The `.zst` test uses the real
`zstd` tool through the real `subprocess.run`. Nothing touches a network.
"""
import gzip
import lzma
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import updateinfo  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "bundle", "updateinfo.xml")
GST = "ALSA-2026:100482"
QT = "ALSA-2026:100696"
NGINX = "ALSA-2026:100744"
NGINX_CORE = "nginx-core-1.26.3-16.el10_3.3.alma.1.x86_64.rpm"
NGINX_MAIN = "nginx-1.26.3-16.el10_3.3.alma.1.x86_64.rpm"
NGINX_STREAM = "nginx-mod-stream-1.26.3-16.el10_3.3.alma.1.x86_64.rpm"
GST_FREE = "gstreamer1-plugins-bad-free-1.26.7-9.el10_3.2.x86_64.rpm"
QT_3D = "qt6-qt3d-6.10.1-1.el10_3.1.x86_64.rpm"


def _fixture():
    with open(FIXTURE, "rb") as f:
        return f.read()


def _all_files(xml):
    return {e.text for e in ET.fromstring(xml).iter("filename")}


def _advisory(xml, adv_id):
    for u in ET.fromstring(xml).findall("update"):
        if u.findtext("id") == adv_id:
            return u
    return None


def _files_of(xml, adv_id):
    return [e.text for e in _advisory(xml, adv_id).iter("filename")]


class ReadTests(unittest.TestCase):
    def test_read_formats(self):
        xml = _fixture()
        with tempfile.TemporaryDirectory() as d:
            plain = os.path.join(d, "updateinfo.xml")
            with open(plain, "wb") as f:
                f.write(xml)
            gz = os.path.join(d, "updateinfo.xml.gz")
            with gzip.open(gz, "wb") as f:
                f.write(xml)
            xz = os.path.join(d, "updateinfo.xml.xz")
            with lzma.open(xz, "wb") as f:
                f.write(xml)
            zst = os.path.join(d, "updateinfo.xml.zst")
            subprocess.run(["zstd", "-q", "-o", zst, plain], check=True)
            for path in (plain, gz, xz, zst):
                with self.subTest(path=os.path.basename(path)):
                    self.assertEqual(updateinfo.read(path, subprocess.run), xml)

    def test_zst_failure_raises(self):
        class Fail:
            returncode = 1
            stdout = b""
            stderr = b"zstd: not in zstd format"

        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return Fail()

        with self.assertRaises(ValueError) as cm:
            updateinfo.read("/x/updateinfo.xml.zst", run)
        self.assertIn("not in zstd format", str(cm.exception))
        self.assertEqual(calls[0][0], ["zstd", "-dc", "/x/updateinfo.xml.zst"])
        self.assertEqual(calls[0][1], {"capture_output": True, "check": False})


class FilterTests(unittest.TestCase):
    def test_keeps_alsa_100744_with_present_package_only(self):
        out, ids = updateinfo.filter_updateinfo(_fixture(), {NGINX_CORE, NGINX_MAIN}, None)
        self.assertEqual(ids, [NGINX])
        self.assertEqual(_files_of(out, NGINX), [NGINX_CORE, NGINX_MAIN])  # file order
        self.assertNotIn(NGINX_STREAM.encode(), out)
        self.assertIsNone(_advisory(out, GST))

    def test_advisory_with_no_package_is_dropped(self):
        present = {GST_FREE, NGINX_CORE}
        out, ids = updateinfo.filter_updateinfo(_fixture(), present, None)
        self.assertEqual(ids, [GST, NGINX])
        self.assertIsNone(_advisory(out, QT))
        self.assertNotIn(QT_3D.encode(), out)
        self.assertNotIn(b"ALSA-2026:100696", out)

    def test_nothing_present_gives_an_empty_valid_file(self):
        out, ids = updateinfo.filter_updateinfo(_fixture(), set(), None)
        self.assertEqual(ids, [])
        root = ET.fromstring(out)
        self.assertEqual(root.tag, "updates")
        self.assertEqual(len(root), 0)

    def test_type_filter(self):
        xml = _fixture().replace(b'type="security"', b'type="enhancement"', 1)  # the first, GST
        everything = _all_files(xml)
        out, ids = updateinfo.filter_updateinfo(xml, everything, ["security", "bugfix"])
        self.assertEqual(ids, [QT, NGINX])
        self.assertIsNone(_advisory(out, GST))

    def test_none_types_keeps_all(self):
        xml = _fixture().replace(b'type="security"', b'type="enhancement"', 1)
        out, ids = updateinfo.filter_updateinfo(xml, _all_files(xml), None)
        self.assertEqual(ids, [GST, QT, NGINX])
        self.assertEqual(_advisory(out, GST).get("type"), "enhancement")

    def test_references_and_severity_unchanged(self):
        before = _advisory(_fixture(), NGINX)
        out, _ids = updateinfo.filter_updateinfo(_fixture(), {NGINX_CORE}, ["security"])
        after = _advisory(out, NGINX)
        self.assertEqual(after.findtext("severity"), "Critical")
        for tag in ("title", "summary", "description", "solution", "issued", "updated"):
            self.assertEqual(ET.tostring(after.find(tag)).strip(), ET.tostring(before.find(tag)).strip(), tag)
        refs = [dict(r.attrib) for r in before.find("references")]
        self.assertEqual(len(refs), 14)
        self.assertEqual([dict(r.attrib) for r in after.find("references")], refs)
        self.assertEqual(dict(after.attrib), dict(before.attrib))

    def test_kept_package_rows_are_unchanged(self):
        before = {p.findtext("filename"): p for p in _advisory(_fixture(), NGINX).iter("package")}
        out, _ids = updateinfo.filter_updateinfo(_fixture(), {NGINX_CORE}, None)
        (kept,) = list(_advisory(out, NGINX).iter("package"))
        self.assertEqual(kept.attrib, before[NGINX_CORE].attrib)
        self.assertEqual(kept.find("sum").text, before[NGINX_CORE].find("sum").text)

    def test_output_is_utf8_with_declaration(self):
        out, _ids = updateinfo.filter_updateinfo(_fixture(), {NGINX_CORE}, None)
        self.assertTrue(out.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"), out[:60])

    def test_external_entities_refused(self):
        evil = (b'<?xml version="1.0"?>\n'
                b'<!DOCTYPE updates [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n'
                b'<updates><update type="security"><id>&x;</id></update></updates>')
        with self.assertRaises(ValueError):
            updateinfo.filter_updateinfo(evil, {NGINX_CORE}, None)

    def test_any_doctype_refused(self):
        plain = b'<?xml version="1.0"?>\n<!DOCTYPE updates>\n<updates/>'
        with self.assertRaises(ValueError):
            updateinfo.filter_updateinfo(plain, set(), None)

    def test_broken_xml_raises_value_error(self):
        with self.assertRaises(ValueError):
            updateinfo.filter_updateinfo(b"<updates><update>", set(), None)


if __name__ == "__main__":
    unittest.main()
