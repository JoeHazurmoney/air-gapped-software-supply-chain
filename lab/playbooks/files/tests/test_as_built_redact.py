"""Tests for as_built_redact.py. Run in the acquire-tools image on the PXE VM: run-tests.sh helpers.

Every secret here is made up. The token and hash shapes are built at run time, so no scanner
finds a token-looking string in this source.
"""
import base64
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "as_built_redact.py")
sys.path.insert(0, os.path.join(HERE, ".."))

import as_built_redact as r  # noqa: E402

PAT = "glpat-" + "FAKE" * 5
RUNNER = "glrt-" + "FAKE" * 4
BCRYPT = "$2a$14$" + "A" * 53
R = "<redacted>"


def run(args, data):
    """Run the real CLI as the play does: python3 -I, bytes in, bytes out."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    p = subprocess.run([sys.executable, "-I", SCRIPT] + args, input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout, p.stderr


def red(text, path="/etc/x.conf"):
    return r.redact(text, path)


class RedactRules(unittest.TestCase):
    def test_gitlab_rb_initial_root_password(self):
        out, n = red("gitlab_rails['initial_root_password'] = 'hunter2-not-real'\n")
        self.assertEqual(out, "gitlab_rails['initial_root_password'] = '%s'\n" % R)
        self.assertEqual(n, 1)

    def test_gitlab_rb_other_keys(self):
        text = ("external_url 'https://10.77.0.130'\n"
                "gitlab_rails['smtp_password'] = 'a-not-real'\n"
                "gitlab_rails['db_password'] = \"b-not-real\"\n"
                "gitlab_rails['otp_key_base'] = 'c-not-real'\n")
        out, n = red(text)
        self.assertEqual(out, ("external_url 'https://10.77.0.130'\n"
                               "gitlab_rails['smtp_password'] = '%s'\n"
                               "gitlab_rails['db_password'] = \"%s\"\n"
                               "gitlab_rails['otp_key_base'] = '%s'\n") % (R, R, R))
        self.assertEqual(n, 3)

    def test_toml_token(self):
        text = ('[[runners]]\n  name = "vet-runner"\n  url = "https://10.77.0.130"\n'
                '  token = "%s"\n' % RUNNER)
        out, n = red(text, "/var/lib/gitlab-runner/config/config.toml")
        self.assertEqual(out, text.replace(RUNNER, R))
        self.assertEqual(n, 1)

    def test_quadlet_environment(self):
        out, n = red("Environment=GITLAB_ROOT_PASSWORD=x1\nEnvironment=TZ=UTC\n")
        self.assertEqual(out, "Environment=GITLAB_ROOT_PASSWORD=%s\nEnvironment=TZ=UTC\n" % R)
        self.assertEqual(n, 1)

    def test_quadlet_environment_quoted_keeps_closing_quote(self):
        out, n = red('Environment="REGISTRY_PASSWORD=x1"\n')
        self.assertEqual(out, 'Environment="REGISTRY_PASSWORD=%s"\n' % R)
        self.assertEqual(n, 1)

    def test_quadlet_secret_line_kept(self):
        text = "Secret=tgta-import-password,type=env,target=SC_PASS\n"
        self.assertEqual(red(text), (text, 0))

    def test_yaml_and_ruby_hash(self):
        out, n = red("password: abc123\n  'api_token' => 'abc123'\n")
        self.assertEqual(out, "password: %s\n  'api_token' => '%s'\n" % (R, R))
        self.assertEqual(n, 2)

    def test_json_and_upper_case_keys(self):
        out, n = red('{"Token": "abc123", "name": "x"}\nDB_PASSWD=abc\n')
        self.assertEqual(out, '{"Token": "%s", "name": "x"}\nDB_PASSWD=%s\n' % (R, R))
        self.assertEqual(n, 2)

    def test_references_kept(self):
        text = ('password_file = "/etc/x"\ntoken: {{ t }}\nPASS=$VAR\nDB_PASSWORD=$VAR\n'
                'tls_secret {file./etc/caddy/s.pem}\nca_token = {file./etc/caddy/t}\n'
                'basic_auth {\n  user {file./etc/caddy/dmz-intake.hash}\n}\n'
                'secret_key = "$SECRET"\nsecret: "{{ s }}"\ntoken = {file.x}\n')
        self.assertEqual(red(text), (text, 0))

    def test_known_shapes_anywhere(self):
        text = "# old token %s\nbasic_auth {\n  intake %s\n}\n" % (PAT, BCRYPT)
        out, n = red(text)
        self.assertEqual(out, "# old token %s\nbasic_auth {\n  intake %s\n}\n" % (R, R))
        self.assertEqual(n, 2)

    def test_other_token_prefixes(self):
        out, n = red("a glrunner-%s b\n" % ("x" * 12))
        self.assertEqual(out, "a %s b\n" % R)
        self.assertEqual(n, 1)

    def test_bcrypt_in_a_secret_key_counts_once(self):
        out, n = red("password: %s\n" % BCRYPT)
        self.assertEqual((out, n), ("password: %s\n" % R, 1))

    def test_key_without_value_kept(self):
        text = "password:\n  nested: 1\ntoken =\n"
        self.assertEqual(red(text), (text, 0))

    def test_secret_value_with_spaces_goes_to_end_of_line(self):
        out, n = red("password: two words here  \n")
        self.assertEqual((out, n), ("password: %s  \n" % R, 1))

    def test_escaped_quote_in_value(self):
        out, n = red('password = "ab\\"cd"\n')
        self.assertEqual((out, n), ('password = "%s"\n' % R, 1))

    def test_crlf_kept(self):
        out, n = red("name = a\r\ntoken = abc\r\nlast = b\r\n")
        self.assertEqual((out, n), ("name = a\r\ntoken = %s\r\nlast = b\r\n" % R, 1))

    def test_redacting_twice_changes_nothing(self):
        once, _ = red("token = 'abc'\nglpat-%s\n" % ("z" * 12))
        self.assertEqual(red(once), (once, 0))

    def test_url_password_redacted(self):
        text = ("proxy = http://user:hunter2-not-real@proxy.lab:3128\n"
                "remote https://ci:abc%40def@gitlab.lab/group/p.git and ftp://:onlypw@h/x\n")
        out, n = red(text)
        self.assertEqual(out, ("proxy = http://user:%s@proxy.lab:3128\n"
                               "remote https://ci:%s@gitlab.lab/group/p.git and ftp://:%s@h/x\n") % (R, R, R))
        self.assertEqual(n, 3)

    def test_url_password_in_quotes_and_with_raw_at_sign(self):
        out, n = red('url: "https://u:p@ss@host/x"\n')
        self.assertEqual((out, n), ('url: "https://u:%s@host/x"\n' % R, 1))

    def test_url_without_password_unchanged(self):
        text = ("a = https://user@host/x\nb = git+ssh://git@host:22/g.git\nc = https://host:8443/p\n"
                "d = https://gitlab.lab/a/b@c\ne = https://host:8080/p/x:y@z\n"
                "f = https://h/x?a=b:c@d\ng = https://h/x#a:b@c\n")
        self.assertEqual(red(text), (text, 0))

    def test_url_references_kept(self):
        text = "a = http://user:$PASS@h/x\nb = http://user:{{ p }}@h/x\nc = http://u:<redacted>@h\n"
        self.assertEqual(red(text), (text, 0))

    def test_url_password_counts_once_under_a_secret_key(self):
        out, n = red("proxy_password: http://u:p@h\n")
        self.assertEqual((out, n), ("proxy_password: %s\n" % R, 1))

    def test_redact_refuses_private_key(self):
        for kind in ("RSA PRIVATE KEY", "PRIVATE KEY", "OPENSSH PRIVATE KEY", "ENCRYPTED PRIVATE KEY"):
            with self.assertRaises(r.PrivateKeyBlock):
                red("x\n-----BEGIN %s-----\nAAAA\n" % kind)

    def test_public_key_block_is_not_a_private_key(self):
        text = "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n"
        self.assertEqual(red(text), (text, 0))

    def test_redact_refuses_denied_path(self):
        with self.assertRaises(r.PathDenied):
            red("x\n", "/etc/caddy-intake/dmz-intake.sha256")


DENIED = [
    "/etc/pki/tls/private/x.key", "/root/a.p12", "/root/a.pfx", "/root/.config/id_rsa",
    "/etc/caddy/dmz-intake.hash", "/etc/caddy-intake/dmz-intake.sha256", "/etc/nginx/.htpasswd",
    "/etc/gitlab/gitlab-secrets.json", "/etc/nexus/nexus-secrets.json", "/etc/x/app-secrets-1.json",
    "/home/u/.docker/auth.json", "/bootc/lab/.lab-secrets/registry-password", "/root/.ssh/authorized_keys",
    "/opt/nexus/etc/nexus.properties",
]
ALLOWED = [
    "/etc/caddy/Caddyfile", "/etc/gitlab/gitlab.rb", "/root/.ssh/id_ed25519.pub", "/home/u/id_rsa.pub",
    "/etc/containers/systemd/registry.container", "/etc/systemd/system/squid.service.d/lab-telemetry.conf",
]


class LongLines(unittest.TestCase):
    """A one-line blob must not stall the capture: the play has no timeout around redact()."""

    def finishes_fast(self, line):
        start = time.perf_counter()
        r.redact(line, "/etc/x")
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_long_word_run(self):
        self.finishes_fast("x = " + "a" * 200000)
        self.finishes_fast("a" * 200000)

    def test_long_run_full_of_secret_words(self):
        self.finishes_fast("token" * 40000)
        self.finishes_fast("password-" * 25000 + " = 1")

    def test_many_pairs_and_separators(self):
        self.finishes_fast("a=" * 100000)
        self.finishes_fast("a: " * 70000)
        self.finishes_fast("token='" * 30000)
        self.finishes_fast("password: a" + " " * 200000 + "b" + " " * 100)

    def test_many_urls(self):
        self.finishes_fast("http://a:b" * 20000)
        self.finishes_fast("http://" * 30000)
        self.finishes_fast("http://u:" + "p" * 200000)

    def test_long_line_still_redacted(self):
        out, n = red("a = %s\ntoken = %s" % ("b" * 100000, "c" * 100000))
        self.assertEqual((out, n), ("a = %s\ntoken = %s" % ("b" * 100000, R), 1))


class DenyList(unittest.TestCase):
    def test_deny_list_entries(self):
        self.assertEqual(len(r.DENY), 14)
        self.assertIsInstance(r.DENY, tuple)
        self.assertNotIn("*.pub", " ".join(r.DENY))

    def test_denied_function(self):
        for p in DENIED:
            self.assertTrue(r.denied(p), p)
        for p in ALLOWED:
            self.assertFalse(r.denied(p), p)

    def test_deny_list(self):
        for p in DENIED:
            code, out, _ = run(["--path", p], "name = x\n")
            self.assertEqual((code, out), (3, b""), p)

    def test_pub_is_not_denied_by_the_cli(self):
        code, out, err = run(["--path", "/root/.ssh/id_ed25519.pub"], "ssh-ed25519 AAAA x\n")
        self.assertEqual((code, out, err), (0, b"ssh-ed25519 AAAA x\n", b"redactions=0\n"))

    def test_filter_paths_mode(self):
        paths = ["/etc/caddy/Caddyfile", "/etc/caddy/dmz-intake.hash", "/etc/gitlab/gitlab.rb",
                 "/etc/caddy-intake/dmz-intake.sha256", "/root/.ssh/id_rsa", "/etc/b.conf"]
        code, out, err = run(["--filter-paths"], "\n".join(paths) + "\n")
        self.assertEqual(code, 0)
        self.assertEqual(out.decode().splitlines(),
                         ["/etc/caddy/Caddyfile", "/etc/gitlab/gitlab.rb", "/etc/b.conf"])
        self.assertEqual(err, b"")

    def test_filter_paths_keeps_pub(self):
        code, out, _ = run(["--filter-paths"], "/root/.ssh/id_ed25519.pub\n")
        self.assertEqual((code, out), (0, b"/root/.ssh/id_ed25519.pub\n"))

    def test_filter_paths_ignores_blank_lines_and_crlf(self):
        code, out, _ = run(["--filter-paths"], "/a\r\n\n/b.key\r\n/c\n")
        self.assertEqual((code, out), (0, b"/a\n/c\n"))

    def test_filter_paths_empty_input(self):
        self.assertEqual(run(["--filter-paths"], "")[:2], (0, b""))


class Cli(unittest.TestCase):
    def test_private_key_block_refused(self):
        code, out, _ = run(["--path", "/etc/x"], "a\n-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n")
        self.assertEqual((code, out), (4, b""))

    def test_not_utf8_refused(self):
        code, out, _ = run(["--path", "/etc/x"], b"\xff\xfe")
        self.assertEqual((code, out), (4, b""))

    def test_no_final_newline_kept(self):
        code, out, err = run(["--path", "/etc/x"], "token = abc")
        self.assertEqual((code, out, err), (0, ("token = %s" % R).encode(), b"redactions=1\n"))

    def test_clean_file_unchanged(self):
        text = (b"{\n\tadmin off\n}\n\n:8443 {\n\ttls /etc/caddy/cert.pem /etc/caddy/cert.key\n"
                b"\treverse_proxy 127.0.0.1:8081\n}\n")
        code, out, err = run(["--path", "/etc/caddy/Caddyfile"], text)
        self.assertEqual((code, out, err), (0, text, b"redactions=0\n"))

    def test_clean_file_without_final_newline_unchanged(self):
        self.assertEqual(run(["--path", "/etc/x"], "a = 1")[:2], (0, b"a = 1"))

    def test_empty_file(self):
        self.assertEqual(run(["--path", "/etc/x"], b""), (0, b"", b"redactions=0\n"))

    def test_non_ascii_text_kept(self):
        text = "# café — notes\nname = über\ntoken = abc\n"
        code, out, _ = run(["--path", "/etc/x"], text)
        self.assertEqual(out.decode("utf-8"), text.replace("abc", R))

    def test_cli_stderr_count(self):
        code, out, err = run(["--path", "/etc/x"], "token = a\npassword = b\nname = c\n")
        self.assertEqual((code, err), (0, b"redactions=2\n"))

    def test_same_input_same_bytes(self):
        data = "token = a\nx = %s\npassword: b\n" % PAT
        self.assertEqual(run(["--path", "/etc/x"], data), run(["--path", "/etc/x"], data))

    def test_b64_mode_decodes_slurp_content(self):
        text = "token = abc\nname = x"
        b64 = base64.b64encode(text.encode()).decode()
        code, out, err = run(["--path", "/etc/x", "--b64"], b64)
        self.assertEqual((code, out, err), (0, ("token = %s\nname = x" % R).encode(), b"redactions=1\n"))

    def test_b64_mode_accepts_wrapped_base64(self):
        text = "name = x\n" * 30 + "token = abc\n"
        b64 = base64.encodebytes(text.encode()).decode()
        code, out, _ = run(["--path", "/etc/x", "--b64"], b64)
        self.assertEqual(out.decode(), text.replace("abc", R))

    def test_b64_mode_not_utf8_refused(self):
        code, out, _ = run(["--path", "/etc/x", "--b64"], base64.b64encode(b"\xff\xfe"))
        self.assertEqual((code, out), (4, b""))

    def test_b64_mode_private_key_refused(self):
        b64 = base64.b64encode(b"-----BEGIN PRIVATE KEY-----\nAAAA\n")
        self.assertEqual(run(["--path", "/etc/x", "--b64"], b64)[:2], (4, b""))

    def test_b64_mode_denied_path(self):
        self.assertEqual(run(["--path", "/etc/a.key", "--b64"], base64.b64encode(b"x"))[:2], (3, b""))

    def test_b64_mode_bad_base64_is_exit_2(self):
        code, out, _ = run(["--path", "/etc/x", "--b64"], "not base64!!")
        self.assertEqual((code, out), (2, b""))

    def test_bad_arguments_exit_2(self):
        for args in ([], ["--path", "/a", "--filter-paths"], ["--filter-paths", "--b64"],
                     ["--b64"], ["--path"], ["--nope"]):
            code, out, _ = run(args, "x\n")
            self.assertEqual((code, out), (2, b""), args)


if __name__ == "__main__":
    unittest.main()
