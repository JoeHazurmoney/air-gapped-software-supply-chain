"""Screenshots of the lab's GitLabs and Nexus, one folder per story.

Runs inside the lab-screenshots container on bootc-lab-pxe (run.sh). The
passwords are read from files mounted read-only at /secrets; the only thing
written is PNG files under /out/<story>/.

    python3 shots.py [STORY|NAME ...]   # none: every page in pages.json
"""
import base64
import json
import os
import sys

from playwright.sync_api import sync_playwright

SITES = {
    "vet": "https://10.77.0.130",    # vet-git01 GitLab
    # vet-git01 again, signed in as the Developer vet-dev in a session of its own (P1-F4-S7), to show
    # what a Developer can't do, such as merge to a protected main.
    "vet-dev": "https://10.77.0.130",
    "dmz": "https://10.77.0.121",    # dmz-git01 GitLab
    "nexus": "https://10.77.0.131",  # vet-store01 Nexus, via caddy-nexus
    "tgta": "https://10.77.0.140",   # tgta-import01 Nexus (target A's store), via caddy-nexus
    # A downloaded file, such as a reviewer page: GitLab shows HTML in a repo as text.
    # run.sh mounts ${SHOTS_FILES:-~/screenshots-files} here, read-only.
    "file": "file:///files",
}
NEXUS_ADMIN_PASSWORD_FILES = {
    "nexus": "nexus-admin-password",
    "tgta": "tgta-nexus-admin-password",
}
GITLAB_PASSWORD_FILES = {
    "vet": "gitlab-root-password",
    "dmz": "dmz-git01-gitlab-root-password",
    "vet-dev": "gitlab-dev-password",
}
GITLAB_USERS = {"vet-dev": "vet-dev"}  # every other GitLab site signs in as root
MODES = ("top", "full", "bottom")


def secret(name):
    with open(os.path.join("/secrets", name)) as f:
        return f.read().strip()


def load_pages(path, stories):
    with open(path) as f:
        pages = json.load(f)
    for p in pages:
        if p["site"] not in SITES or p.get("mode", "top") not in MODES:
            sys.exit("bad entry in %s: %r" % (path, p))
    if stories:  # each word is a story, or one entry's name
        unknown = set(stories) - {p["story"] for p in pages} - {p["name"] for p in pages}
        if unknown:
            sys.exit("no pages for: " + ", ".join(sorted(unknown)))
        pages = [p for p in pages if p["story"] in stories or p["name"] in stories]
    return pages


def gitlab_login(ctx, site):
    page = ctx.new_page()
    page.goto(SITES[site] + "/users/sign_in")
    page.fill("#user_login", GITLAB_USERS.get(site, "root"))
    page.fill("#user_password", secret(GITLAB_PASSWORD_FILES[site]))
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")
    if "/users/sign_in" in page.url:
        sys.exit("GitLab sign-in failed: " + SITES[site])
    page.close()


def nexus_login(ctx, site):
    b64 = lambda s: base64.b64encode(s.encode()).decode()
    r = ctx.request.post(SITES[site] + "/service/rapture/session",
                         form={"username": b64("admin"), "password": b64(secret(NEXUS_ADMIN_PASSWORD_FILES[site]))})
    if r.status != 204:
        sys.exit("Nexus sign-in failed: HTTP %d" % r.status)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    pages = load_pages(os.path.join(here, "pages.json"), set(sys.argv[1:]))
    sites = {p["site"] for p in pages}
    failed = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        # The lab CA isn't in the browser's store; these are screenshots, not checks.
        def context():
            return browser.new_context(viewport={"width": 1440, "height": 960},
                                       ignore_https_errors=True, color_scheme="light")
        ctx = context()
        # vet-dev shares vet-git01's address, so its sign-in cookie needs a context of its own.
        dev_ctx = context() if "vet-dev" in sites else None
        for site in ("vet", "dmz"):
            if site in sites:
                gitlab_login(ctx, site)
        if dev_ctx is not None:
            gitlab_login(dev_ctx, "vet-dev")
        for site in ("nexus", "tgta"):
            if site in sites:
                nexus_login(ctx, site)
        for p in pages:
            # A fresh tab each time, so a page that crashes its tab can't fail the next one.
            page = (dev_ctx if p["site"] == "vet-dev" else ctx).new_page()
            mode = p.get("mode", "top")
            out = os.path.join("/out", p["story"], p["name"] + ".png")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            try:
                # `timeout_s` is for a heavy page, such as a big drop's reviewer page.
                page.goto(SITES[p["site"]] + p["path"], wait_until="load" if p["site"] == "file" else "networkidle",
                          timeout=1000 * p.get("timeout_s", 60))
                # Nexus's UI keeps rendering after the network goes idle
                page.wait_for_timeout(2500 if p["site"] in NEXUS_ADMIN_PASSWORD_FILES else 1000)
                if p.get("click"):  # open a row of a list, for pages that have no URL of their own
                    page.get_by_text(p["click"], exact=True).first.click()
                    page.wait_for_timeout(2500)
                if p.get("scroll_to"):  # bring a heading or row to the top of the screen
                    # Then undo any sideways scroll (a code line's text starts after its indent) and
                    # step back a little, so a sticky header doesn't hide the target.
                    page.get_by_text(p["scroll_to"], exact=True).locator("visible=true").first.evaluate(
                        "e => { e.scrollIntoView({block: 'start'});"
                        " let back = 120;"
                        " for (let a = e; a; a = a.parentElement) {"
                        "   a.scrollLeft = 0;"
                        "   if (back && a.scrollTop > 0) { a.scrollTop -= back; back = 0; } }"
                        " if (back) { window.scrollBy(0, -back); } }")
                    page.wait_for_timeout(1000)
                if mode == "bottom":  # the end of a job log
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(1500)
                page.screenshot(path=out, full_page=(mode == "full"))
                print("ok  ", p["story"], p["name"])
            except Exception as e:  # keep going; report at the end
                failed.append(p["name"])
                print("FAIL", p["story"], p["name"], str(e).splitlines()[0])
            finally:
                page.close()
        browser.close()
    if failed:
        sys.exit("failed: " + ", ".join(failed))


if __name__ == "__main__":
    main()
