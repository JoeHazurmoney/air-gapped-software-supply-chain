"""Git, Nexus, skopeo and the clock for promote.py, and its report lines (story P1-F5-S1, #142).

Split from promote.py to keep that file short. promote.py re-exports both classes, so a test can still
subclass `promote.Services`.
"""
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import approved
from gitrepo import GitBranch
from promo_git import IndexBranch
from promote_move import Images

CLONE_TIMEOUT = 600  # seconds, for a branch another job writes
CONFIG_FILE = Path(__file__).resolve().parent.parent / "promotion.json"  # the seed puts it at the project's root
MAX_JOB_JSON = 1 << 20  # bytes; the job API's answer is a few kilobytes
_SECRETS = ("PROMOTION_PASSWORD", "PROMOTIONS_TOKEN", "BUNDLES_TOKEN", "CI_JOB_TOKEN")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The job token goes to the pinned address only. A redirect is a fault, not a second place to send it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Services:
    """Git, Nexus, skopeo and the clock. Tests subclass this."""

    def config(self):
        """promotion.json, parsed: the checked-out copy from the vetting project's protected main."""
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)

    def job_user(self, api, token, cafile):
        """GET <api>/job with the job token: the job as GitLab knows it, which names the user who started it.

        Returns the parsed JSON. Any failure is an OSError or a ValueError. The call goes to `api` only
        and follows no redirect.
        """
        ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect)
        req = urllib.request.Request(api + "/job", headers={"JOB-TOKEN": token, "Accept": "application/json"})
        try:
            with opener.open(req, timeout=30) as resp:
                body = resp.read(MAX_JOB_JSON + 1)
        except http.client.HTTPException as err:
            raise OSError("%s" % type(err).__name__)
        if len(body) > MAX_JOB_JSON:
            raise ValueError("the job API's answer is too large")
        return json.loads(body)

    def git(self, kind, workdir, env, cafile):
        """A clone of `catalog`, `drops`, `vetting` (the bundles project's branches) or `index` (promotions, main)."""
        if kind == "catalog":
            b = GitBranch(workdir, env["CATALOG_URL"], "gitlab-ci-token", env["CI_JOB_TOKEN"], cafile, "main")
        elif kind in ("drops", "vetting"):
            b = GitBranch(workdir, env["BUNDLES_URL"], "promotion-bot", env["BUNDLES_TOKEN"], cafile, kind,
                          author=("promotion-bot", "promotion-bot@vet-git01"))
        elif kind == "index":
            b = IndexBranch(workdir, env["PROMOTIONS_URL"], "promotion-bot", env["PROMOTIONS_TOKEN"], cafile)
        else:
            raise ValueError("no such branch kind")
        b.clone(timeout=CLONE_TIMEOUT)
        return b

    def writer(self, env, cafile):
        return approved.Writer(env["NEXUS_URL"], env["PROMOTION_USER"], env["PROMOTION_PASSWORD"], cafile)

    def images(self, env, cafile, workdir):
        certs = None
        if cafile:
            certs = os.path.join(workdir, "certs")
            os.mkdir(certs)
            shutil.copyfile(cafile, os.path.join(certs, "ca.crt"))
        return Images(workdir, env["NEXUS_DOCKER"], env["NEXUS_DOCKER_APPROVED"], env["PROMOTION_USER"],
                      env["PROMOTION_PASSWORD"], certs)

    def tool_runner(self):
        """How oc-mirror is run. A test swaps in a fake."""
        return subprocess.run

    def oc_release_file(self):
        """The file the image build wrote: the oc-mirror release and its tarball hash."""
        return "/usr/local/share/oc-mirror/release"

    def now(self):
        return datetime.now(timezone.utc)

    def hook(self, step):
        """Called after each move step. A test raises here to stand in for a crash."""


class Reporter:
    """Prints each line and keeps it for the report. Secrets and line breaks never get through."""

    def __init__(self, env):
        self.secrets = sorted({env[n] for n in _SECRETS if env.get(n)}, key=len, reverse=True)
        self.lines = []

    def clean(self, text):
        text = str(text)
        for s in self.secrets:
            text = text.replace(s, "***")
        return re.sub(r"[\r\n]+", " ", text)[:400]

    def say(self, code, hex12, detail=""):
        line = {"code": self.clean(code), "hex12": self.clean(hex12), "detail": self.clean(detail)}
        self.lines.append(line)
        print("%(code)s %(hex12)s %(detail)s" % line, flush=True)
