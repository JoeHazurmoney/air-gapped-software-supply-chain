"""Tests for job log cleaning, redaction and cutting in gitlab_snapshot.py (PC-F1-S1, #186).

Fake secrets are built at run time. No secret-like string is written in this file.
"""
import os
import secrets
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import gitlab_snapshot as g  # noqa: E402

ESC = "\x1b"
PREFIXES = ("glpat", "glrt", "glcbt", "gldt", "glptt", "glft", "glimt", "glagent", "gloas", "glsoat")


def rand(n=20):
    return secrets.token_urlsafe(n)[:n]


class CleanTests(unittest.TestCase):
    def test_clean_strips_ansi_sections_and_cr(self):
        raw = (ESC + "[0KRunning with gitlab-runner 19.6.0" + ESC + "[0;m\n"
               "section_start:1795912497:prepare_executor\r" + ESC + "[0K\n"
               + ESC + "[36;1mPreparing the executor" + ESC + "[0;m\n"
               "Downloading 10%\rDownloading 55%\rDownloading 100%\r\n"
               "section_end:1795912498:prepare_executor\r" + ESC + "[0K\n"
               "done\n")
        self.assertEqual(g.clean_trace(raw.encode()),
                         "Running with gitlab-runner 19.6.0\nPreparing the executor\nDownloading 100%\ndone\n")

    def test_clean_strips_timestamp_prefix(self):
        # The shape of a real trace (probe samples/log.txt): `<ISO timestamp> <hex><O|E>[+] ` and ANSI codes.
        raw = (
            "2026-11-29T00:34:57.848872Z 00O " + ESC + "[0KRunning with gitlab-runner 19.6.0 (9e4c6b50)" + ESC + "[0;m\n"
            "2026-11-29T00:34:57.848956Z 00O section_start:1795912497:prepare_executor\r" + ESC + "[0K\n"
            "2026-11-29T00:34:57.848959Z 00O+" + ESC + "[0K" + ESC + "[36;1mPreparing the \"docker\" executor"
            + ESC + "[0;m" + ESC + "[0;m\n"
            "2026-11-29T00:34:57.917106Z 00O " + ESC + "[32;1mUsing default image" + ESC + "[0;m\n"
            "2026-11-30T06:43:03.248906Z 01E Uploading artifacts as \"archive\"" + ESC + "[0;m\n"
            "2026-11-30T06:43:03.248907Z 01O \n"
            "2026-11-30T06:43:03.248908Z 01O last line\n")
        text = g.clean_trace(raw.encode())
        self.assertEqual(text, "Running with gitlab-runner 19.6.0 (9e4c6b50)\n"
                               "Preparing the \"docker\" executor\nUsing default image\n"
                               "Uploading artifacts as \"archive\"\n\nlast line\n")
        self.assertNotIn("2026-11", text)

    def test_clean_keeps_a_line_that_is_not_prefixed(self):
        self.assertEqual(g.clean_trace(b"plain line\n2026 is a year\n"), "plain line\n2026 is a year\n")

    def test_clean_survives_bad_bytes_and_empty(self):
        self.assertIn("ok", g.clean_trace(b"\xff\xfe ok\n"))
        self.assertEqual(g.clean_trace(b""), "")


class RedactTests(unittest.TestCase):
    def planted(self):
        """(line, secret part, count) for each shape. The secret part must not survive."""
        out = []
        for p in PREFIXES:
            r = rand()
            out.append(("see %s-%s here" % (p, r), r, 1))
        r = rand()
        out.append(("see %s%s here" % ("GR13" + "48941", r), r, 1))
        r = rand()
        out.append(("git clone https://deploy:%s@git.example.test/x.git" % r, r, 1))
        r = rand()
        out.append(("curl -H 'PRIVATE-TOKEN: %s' https://x.invalid/api" % r, r, 1))
        r = rand()
        out.append(('curl -H "JOB-TOKEN: %s" https://x.invalid/api' % r, r, 1))
        r = rand()
        out.append(("Authorization: Bearer %s" % r, r, 1))
        r = rand()
        out.append(("authorization: Basic %s" % r, r, 1))
        r = rand()
        out.append(("Proxy-Authorization: Basic %s" % r, r, 1))
        r = rand(40)
        pem = "\n".join(["-----BEGIN " + "OPENSSH PRIVATE KEY-----", r, rand(40), "-----END " + "OPENSSH PRIVATE KEY-----"])
        out.append(("before\n%s\nafter" % pem, r, 1))
        for key in ("password", "passwd", "secret", "token", "DB_PASSWORD", "RH_PULL_SECRET_B64", "CI_JOB_TOKEN"):
            r = rand()
            out.append(("%s=%s" % (key, r), r, 1))
        r = rand()
        out.append(('export password="%s"' % r, r, 1))
        return out

    def test_redact_each_shape(self):
        for line, secret, _n in self.planted():
            with self.subTest(line=line.split(secret)[0][:30]):
                text, count = g.redact(line)
                self.assertNotIn(secret, text)
                self.assertGreaterEqual(count, 1)

    def test_redact_counts(self):
        shapes = self.planted()
        text, count = g.redact("\n".join(line for line, _s, _n in shapes))
        self.assertEqual(count, sum(n for _l, _s, n in shapes))
        for _line, secret, _n in shapes:
            self.assertNotIn(secret, text)

    def test_redact_keeps_the_words_around_a_secret(self):
        r = rand()
        text, _ = g.redact("before\nPRIVATE-TOKEN: %s\nafter https://git.example.test/x.git" % r)
        self.assertIn("before\n", text)
        self.assertIn("PRIVATE-TOKEN", text)
        self.assertIn("after https://git.example.test/x.git", text)

    def test_redact_runner_upload_line(self):
        # The runner prints the job's JWT in `token=...`. A real one starts with the header part eyJ.
        r = rand(60)
        text, count = g.redact('Uploading artifacts as "archive" to coordinator... 201 Created  id=1258 status=201 token=%s' % r)
        self.assertNotIn(r, text)
        self.assertEqual(count, 1)
        self.assertIn("id=1258 status=201", text)

    def test_redact_keeps_ordinary_text(self):
        digest = "".join("0123456789abcdef"[(i * 7) % 16] for i in range(64))
        lines = [
            "%s  content/feed/clamav-db/bytecode.cvd" % digest,
            "Using docker image sha256:%s for 10.77.0.10:5000/bootstrap/helper@sha256:%s" % (digest, digest),
            "clone https://10.77.0.130/supply-chain/vetting.git and ssh://10.77.0.130:2222/supply-chain/x.git",
            "https://host.example.test:8080/path?email=someone@host.example.test",
            "token=[MASKED]",
            "https://[MASKED]@git.example.test/x.git",
            "SECRET_SCOPE acquire-catalog INTAKE_TOKEN=set",
            "SECRET_SCOPE acquire-catalog RH_PULL_SECRET_B64=unset",
            "the token was rotated; a password is not shown here",
            "gl is short and glpat-short stays",
        ]
        text = "\n".join(lines)
        out, count = g.redact(text)
        self.assertEqual(out, text)
        self.assertEqual(count, 0)

    def test_redact_unfinished_key_block_to_the_end(self):
        r = rand(40)
        text, count = g.redact("a\n-----BEGIN " + "PRIVATE KEY-----\n" + r + "\nmore")
        self.assertEqual(count, 1)
        self.assertNotIn(r, text)
        self.assertTrue(text.startswith("a\n"))


class CutTests(unittest.TestCase):
    def test_cut_keeps_head_and_tail_with_marker(self):
        text = "".join("line %d\n" % i for i in range(1, 101))
        out, total, kept = g.cut(text, 10, 5)
        self.assertEqual((total, kept), (100, 15))
        lines = out.splitlines()
        self.assertEqual(lines[:10], ["line %d" % i for i in range(1, 11)])
        self.assertEqual(lines[-5:], ["line %d" % i for i in range(96, 101)])
        self.assertEqual(len(lines), 16)
        self.assertIn("85 lines cut", lines[10])
        self.assertNotIn("line 50", out)

    def test_cut_short_log_unchanged(self):
        text = "a\nb\nc\n"
        self.assertEqual(g.cut(text, 2, 1), (text, 3, 3))
        self.assertEqual(g.cut(text, 1, 1)[1:], (3, 2))
        self.assertEqual(g.cut("", 5, 5), ("", 0, 0))


if __name__ == "__main__":
    unittest.main()
