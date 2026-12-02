"""Helpers for the tests that run the whole import, `main` (P1-F7-S2, #159): a base test case with a
state folder, an alias file and a fake store, and a way to answer the closure request."""
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fakes  # noqa: E402
import import_bundle as ib  # noqa: E402
import make_test_bundle as mtb  # noqa: E402

NAME = mtb.NAME
PASSWORD = "S3cret-pw!x9"
REGISTRY = "10.77.0.140:5000"
STORE_URL = "https://10.77.0.140"
OLD_ALIAS = "# the alias before the import\nuri replace /old/ /older/\n"
OK = {"ok": True, "problems": []}
HOST = "tgta-import01"

GITLAB_AND_ALMA = [
    {"catalog": "gitlab-runner-image", "ref": "v19.6.1", "version": "v19.6.1", "form": "oci"},
    {"catalog": "almalinux-bootc-10.3", "ref": "10.3-2026.01", "version": "10.3-2026.01", "form": "oci"},
    {"catalog": "almalinux-bootc-10.3", "ref": "10.3-2026.02", "version": "10.3-2026.02", "form": "docker-v2"},
]


class Clock:
    """A fake monotonic clock that only moves when the code sleeps."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


class RunCase(unittest.TestCase):
    def setUp(self):
        self.state = fakes.temp_dir(self)
        self.scratch = fakes.temp_dir(self)
        self.alias_dir = fakes.temp_dir(self)
        self.alias = os.path.join(self.alias_dir, "alias.caddy")
        with open(self.alias, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(OLD_ALIAS)
        self.prev = os.path.join(self.state, "alias.caddy.prev")
        self.password_file = os.path.join(fakes.temp_dir(self), "password")
        with open(self.password_file, "w", encoding="utf-8") as fh:
            fh.write(PASSWORD + "\n")
        self.ca_dir = fakes.temp_dir(self)
        self.store = fakes.FakeStore()
        self.media = self.bundle = None

    # --- the media and the store -------------------------------------------------------------------------

    def make(self, name=None, **kwargs):
        if name:
            kwargs["name"] = name
        media_root, bundle = fakes.media_root(self, **kwargs)
        self.media, self.bundle = media_root, bundle
        return bundle

    def seed_image(self, repo, tag, digest):
        self.store.docker.setdefault(repo, {})[tag] = ("old-%s-%s" % (repo, tag), digest)

    def plan(self, store=None):
        return ib.verify(self.bundle, store or self.store, self.state, self.scratch)

    # --- running main ------------------------------------------------------------------------------------

    def argv(self, media=None):
        return ["--source", media or self.media, "--state", self.state, "--scratch", self.scratch,
                "--alias", self.alias, "--store-url", STORE_URL, "--registry", REGISTRY,
                "--password-file", self.password_file, "--ca-dir", self.ca_dir]

    def reply_path(self):
        return os.path.join(self.state, "closure.reply")

    def write_reply(self, reply):
        text = reply if isinstance(reply, str) else json.dumps(reply)
        with open(self.reply_path(), "w", encoding="utf-8") as fh:
            fh.write(text + "\n")

    def run_main(self, reply=OK, store=None, media=None, clock=None, env=None, on_request=None, **kwargs):
        """Run `main`, answering the closure request with `reply` (a dict or text; None gives no answer).
        Returns `(exit code, the final record, all the text printed)`."""
        out = io.StringIO()
        clock = clock or Clock()
        self.requests_seen = []

        def sleep(seconds):
            text = out.getvalue()
            if not self.requests_seen and "CLOSURE " in text:
                self.requests_seen.append(text)
                if on_request:
                    on_request()
                if reply is not None:
                    self.write_reply(reply)
            clock.sleep(seconds)

        environ = {"SC_BLOBSTORE_FREE": str(10 ** 12), "SC_HOST": HOST}
        environ.update(env or {})
        code = ib.main(self.argv(media), env=environ, store=store or self.store, sleep=sleep, clock=clock,
                       out=out, **kwargs)
        text = out.getvalue()
        lines = text.splitlines()
        return code, json.loads(lines[-1]), text
