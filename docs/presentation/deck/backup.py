"""The divider and the 30 backup slides (B1 to B30), with their speaker notes.

Each backup slide supports one core slide and still follows the deck's rules: one idea,
a headline, at most five bullets and a visual. B29 and B30 support no single slide.
"""
from pathlib import Path

from pptx.util import Inches, Pt

from deck import diagrams
from deck.primitives import (
    _style_run,
    _textbox,
    add_bullets,
    add_image,
    add_slide,
    add_table,
    add_terminal,
)
from deck.theme import (
    COLORS,
    CONTENT_W_IN,
    FULL_BOX,
    MARGIN_IN,
    VISUAL_BOX,
    Box,
)

IMG = Path(__file__).resolve().parent.parent / "img"
V = VISUAL_BOX
BULLET_PT = 18  # detail slides: a notch under the core slides' 20 pt
# A wide picture (a crop over about 800 px) needs a wider box so it is not enlarged past
# the point where its text turns blurry; the bullets take a narrower column beside it.
WIDE_BULLETS = Box(0.6, 2.1, 3.4, 4.75)
WIDE = Box(4.15, 2.1, 8.58, 4.75)
MIDDLE_DOT = "·"

# B28's counts are written in as constants, so the build stays offline and reproducible
# (controller ruling R7). Re-count them before a later talk.
#   PRS_MERGED: `gh pr list --state merged` count, 2026-12-01T02:51Z (the evening of 2026-11-30).
#   STORIES_DONE: the Phase 1 stories in the Kanban "done" lane, 2026-11-30.
#   LAB_VMS: the as-built inventory's host list.
#   BUNDLE_*: bundle target-a-2026.11-3, from the P1-F6-S2 record.
#   MERGE_TO_VETTING_S: P1-F4-S6, the first run (7.4 s on the second).
PRS_MERGED = 80
STORIES_DONE = 50
LAB_VMS = 8
BUNDLE_FILES = 279
BUNDLE_SIZE = "7.6 GB"
MERGE_TO_VETTING_S = 7
CHECKED_ON = "2026-11-30"


def _img(name: str) -> Path:
    return IMG / name


def _new(prs, n: int, supports: int | None, headline: str, notes: str):
    """A backup slide: the act label names the slide it supports; the number reads B<n>."""
    act = "Backup" if supports is None else f"Backup {MIDDLE_DOT} supports slide {supports}"
    return add_slide(prs, headline=headline, notes=notes.strip(), act=act, number=f"B{n}")


def _table_pt(slide, pt: float) -> None:
    """Resize every run in the slide's table. The primitive's default is 14 pt."""
    table = next(s for s in slide.shapes if s.name == "visual:table").table
    for row in table.rows:
        for cell in row.cells:
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(pt)


# ------------------------------------------------------------------ the divider


def divider(prs) -> None:
    notes = """
That is the end of the main talk. The slides from here are backup.
I use them only if someone asks for more detail on a step.
Each one supports one slide from the talk, and its label at the top says which.

Takeaway: The backup slides hold the detail, if you want it.
"""
    slide = add_slide(prs, headline="Backup", notes=notes.strip())
    head = next(s for s in slide.shapes if s.name == "headline")
    head.top, head.height = Inches(2.3), Inches(1.3)
    head.text_frame.paragraphs[0].runs[0].font.size = Pt(44)
    rule = next(s for s in slide.shapes if s.name == "accent-rule")
    rule.top = Inches(3.7)
    sub = _textbox(slide, Box(MARGIN_IN, 3.95, CONTENT_W_IN, 0.55), "subtitle")
    run = sub.text_frame.paragraphs[0].add_run()
    run.text = "Detail for questions"
    _style_run(run, 24, COLORS["ink"])


# ------------------------------------------------------------------ B1 to B8


def b01(prs) -> None:
    notes = """
This table backs up slide 2. Each row is a risk that could happen with the manual way. Next to it is the check we built that removes it.
I'm not saying any of these has happened. I'm saying nothing stops them today.
The closure check proves every dependency is in the bundle. Vetting re-tests signatures, scans for malware, matches each file to the catalog, and runs vulnerability and secret scans.
The 16-link trace shows where a file came from.

Takeaway: Every risk on slide 2 has a check that we built and ran.
"""
    slide = _new(prs, 1, 2, "Each risk, and the check that removes it", notes)
    add_table(
        slide,
        ["A risk today (it could happen)", "The check we built"],
        [
            ["A dependency could be missed", "Closure check on the whole bundle, before the crossing"],
            ["A tampered package could pass", "Vendor signature, seal and hash re-checked inside"],
            ["Malware could ride along", "ClamAV scan in the vetting enclave"],
            ["An unlisted file could arrive", "Catalog match rejects anything not in the catalog"],
            ["A known flaw or a secret could ship",
             "SBOM, vulnerability and secret scans; a person approves fixable Critical and High"],
            ["Nobody could say where a file came from", "A 16-link trace back to the vendor's key"],
        ],
        Box(FULL_BOX.left, FULL_BOX.top, FULL_BOX.width, 4.5),
        col_widths=[2.2, 3.6],
    )
    _table_pt(slide, 16)


def b02(prs) -> None:
    notes = """
This backs up slide 3. Three people make the decisions in this system, and every decision leaves a record.
The catalog owner decides what we run. The approver decides on the risky items, such as a fixable Critical or High finding. The target owner decides what ships to their target.
The system does the checking. People make the calls.

Takeaway: People make the decisions, and the system keeps the evidence.
"""
    slide = _new(prs, 2, 3, "Who does what: catalog owner, approver, target owner", notes)
    add_bullets(slide, [
        "Catalog owner edits the list in Git",
        "Approver decides on fixable Critical and High items",
        "Target owner picks what ships to a target",
        "Each decision leaves a record",
    ], size=BULLET_PT)
    diagrams.roles(slide, V)


def b03(prs) -> None:
    notes = """
This backs up slide 4. Phase 2 is called Trust. It adds two signing keys. A promotion key signs each vetting record, and a bundle key signs each bundle.
The import then fails closed. That means an unsigned, changed or replayed bundle is refused, and the store stays as it was.
Gate 2 tests exactly that. The draft stories for this phase came out of the Gate 1 walk.

Takeaway: Phase 2 turns our evidence into signed evidence.
"""
    slide = _new(prs, 3, 4, "Phase 2, Trust: signing keys and fail-closed imports", notes)
    add_bullets(slide, [
        "Two keys: promotion and bundle",
        "Gate 2: only signed bundles import",
        "Unsigned or replayed bundles are refused",
        "Draft stories came from the Gate 1 walk",
    ], size=BULLET_PT)
    add_table(
        slide,
        ["Feature", "What it adds"],
        [
            ["P2-F1 Lab HSM and keys", "Two keys, never exported"],
            ["P2-F2 More vetting", "SBOMs, a second scanner, licence checks"],
            ["P2-F3 Signed attestations", "The promotion key signs each record"],
            ["P2-F4 Lockfile baselines", "Each bundle maps to a tagged lockfile"],
            ["P2-F5 Signed bundles", "The bundle key signs the manifest"],
            ["P2-F6 Import fails closed", "Checks both signatures and every hash"],
            ["P2-F7 All targets onboarded", "A second target gets only what it lists"],
        ],
        Box(V.left, V.top, V.width, 4.2),
        col_widths=[2.7, 4.2],
    )


def b04(prs) -> None:
    notes = """
This backs up slide 4 too. Phase 3 is called Automate. Policy as code replaces a person reading reports, and monthly bundles carry only what changed.
A drift report compares what we approved, what we delivered and what is installed. Signed recall lists block a withdrawn file on every target.
The last two features keep the DMZ host and the intake path tidy and narrow.

Takeaway: Phase 3 makes the proven path faster and safer to run.
"""
    slide = _new(prs, 4, 4, "Phase 3, Automate: policy, change-only bundles, recall lists", notes)
    add_bullets(slide, [
        "Policy gates replace manual report reading",
        "Bundles carry only what changed",
        "Recall lists block withdrawn files",
    ], size=BULLET_PT)
    add_table(
        slide,
        ["Feature", "What it adds"],
        [
            ["P3-F1 Policy gates", "Policy as code judges the results"],
            ["P3-F2 Change-only bundles", "Only what changed since last import"],
            ["P3-F3 Drift report", "Approved, delivered and installed"],
            ["P3-F4 Signed recall lists", "A withdrawn file is blocked everywhere"],
            ["P3-F5 Rollback and search", "Roll back locally; search the SBOMs"],
            ["P3-F6 Internal builds join", "Our own images get the same checks"],
            ["P3-F7 DMZ host hygiene", "Keep acquire01 known-good"],
            ["P3-F8 Intake hardening", "Watch and narrow the one DMZ flow"],
        ],
        Box(V.left, V.top, V.width, 4.6),
        col_widths=[2.7, 4.2],
    )


def b05(prs) -> None:
    notes = """
This backs up slide 5. The whole lab runs as eight virtual machines on one PC. Two are in the DMZ, two are in the vetting enclave, and three are on target A.
The eighth, bootc-lab-pxe, installs the others and serves the image registry.
A firewall guards Crossing 1. Crossing 2 is a disk file that a script moves, standing in for real media.

Takeaway: The whole design fits on one PC, so we can rebuild it anytime.
"""
    slide = _new(prs, 5, 5, "The lab: eight VMs on one PC", notes)
    add_bullets(slide, [
        "Eight VMs share one PC and one switch",
        "DMZ: acquire01 and dmz-git01",
        "Vetting: GitLab and the Nexus store",
        "Target A: import host and two pilots",
        "bootc-lab-pxe installs and serves images",
    ], size=BULLET_PT)
    diagrams.lab_architecture(slide, V)


def b06(prs) -> None:
    notes = """
This backs up slide 5 as well. The lab uses stand-ins, so that one PC can run it. AlmaLinux stands in for RHEL, and firewall rules stand in for an appliance.
A disk file stands in for the one-way media. Nexus CE stands in for Nexus Pro, and GitLab CE stands in for GitLab with required approvers. SoftHSM2 will stand in for a hardware key store in Phase 2.
Switching to RHEL changes only the base image.

Takeaway: The stand-ins change the parts, not the process.
"""
    slide = _new(prs, 6, 5, "Lab stand-ins versus production", notes)
    add_bullets(slide, [
        "Stand-ins keep the lab cheap",
        "Same process, different parts",
        "Switching to RHEL changes only the base image",
        "Production needs Sonatype's no-telemetry promise in writing",
        "Lab records last 60 days; production, a year",
    ], size=BULLET_PT)
    add_table(
        slide,
        ["The design says", "The lab uses"],
        [
            ["RHEL 10.2", "AlmaLinux 10.2"],
            ["A firewall appliance", "firewalld and nftables rules"],
            ["One-way media", "A VHDX file moved by script"],
            ["Nexus Pro", "Nexus CE 3.98.3"],
            ["GitLab, required approvers", "GitLab CE, approvals not enforced"],
            ["A hardware key store", "SoftHSM2, in Phase 2"],
        ],
        Box(V.left, V.top, V.width, 3.9),
        col_widths=[1.0, 1.2],
    )


def b07(prs) -> None:
    notes = """
This backs up slide 5 too. It shows what a job container on acquire01 could reach, before and after the firewall rules.
Before, it could open many ports on the vetting servers. After, it can reach only port 8443 on the vetting store. The vetting git server shows nothing open.
Everything else from the DMZ is rejected and logged. To be clear, the lab proves the rules. It does not prove a real firewall appliance.

Takeaway: The DMZ has one door in, and everything else is refused.
"""
    slide = _new(prs, 7, 5, "The firewall allows one flow, and logs the rest", notes)
    add_bullets(slide, [
        "Before: acquire01 reached many ports",
        "After: vet-store01 port 8443 only",
        "After: vet-git01 shows no open port",
        "Other DMZ traffic is rejected and logged",
        "The lab proves the rules, not the appliance",
    ], size=BULLET_PT)
    add_image(slide, _img("before-reach-inset.png"), Box(V.left, V.top + 0.35, V.width, 1.6),
              caption="Before: what acquire01 could open on each host")
    add_image(slide, _img("after-reach-inset.png"), Box(V.left, V.top + 2.2, V.width, 1.7),
              caption="After: one open port on vet-store01, none on vet-git01")


def b08(prs) -> None:
    notes = """
This backs up slide 6. Nexus is the store inside vetting, and its roles decide who can touch what.
The DMZ's role can only add files. The intake job reads the raw area and writes to quarantine. Vetting reads quarantine. Promotion writes to the approved store. The bundle build only reads from approved.
Anonymous users can read nothing.

Takeaway: Each account can do one job, and nothing more.
"""
    slide = _new(prs, 8, 6, "Who can touch what in the store", notes)
    add_bullets(slide, [
        "dmz-intake can only add files",
        "Intake job reads raw, writes quarantine",
        "Vetting reads quarantine",
        "Promotion writes the approved store",
        "Bundle reads approved; anonymous reads nothing",
    ], size=BULLET_PT)
    add_image(slide, _img("nexus-roles-inset.png"), V,
              caption="Nexus roles: the five supply-chain service roles")


# ------------------------------------------------------------------ B9 to B13


def b09(prs) -> None:
    notes = """
This backs up slide 8. It is one catalog entry, for the gitlab-runner image, as it stood at version 19.6.0.
Each entry is a small file with answers to five questions. What is it? Where is it pinned? Who owns it, and when does support end? How do we verify it? What are its license and size?
The pin is a digest, which is a fingerprint of the exact image. A tag could move. A digest cannot.

Takeaway: One small file says exactly what we run and why we trust it.
"""
    slide = _new(prs, 9, 8, "Inside a catalog entry", notes)
    add_bullets(slide, [
        "One small file per product",
        "Pinned by digest, not by tag",
        "Owner and support end date",
        "How it is verified",
        "License and size",
    ], size=BULLET_PT)
    add_image(slide, _img("entry-gitlab-runner-image-inset.png"), V,
              caption="gitlab-runner image entry, pinned by digest, as of 19.6.0")


def b10(prs) -> None:
    notes = """
This backs up slide 8 too. It shows adding a new product as a merge request. The example is the Snort 3 community rules.
The merge request answers five questions. A script measures the file's hash and size, so I don't type them.
From my first command to the final verdict took 73 minutes. About 3 minutes of that was typing. The rest was mostly waiting on scheduled jobs.

Takeaway: Adding a product is about 3 minutes of typing.
"""
    slide = _new(prs, 10, 8, "Adding a new product takes about 3 minutes of typing", notes)
    add_bullets(slide, [
        "Five questions answered in one merge request",
        "A script measures the hash and size",
        "Example: a Snort 3 rule set",
        "73 minutes to verdict, 3 minutes typed",
        "The rest is waiting on scheduled jobs",
    ], box=WIDE_BULLETS, size=BULLET_PT)
    add_image(slide, _img("dmz-mr-pin-output-inset.png"), WIDE,
              caption="Merge request: the five answers and the script's output")


def b11(prs) -> None:
    notes = """
This backs up slide 9. For every package and metadata file the acquire job fetched, it wrote one record.
Each record says what the file is and where it came from. It says how the file was checked, for example with gpg against the pinned key. It also names the catalog commit that asked for it.
These records travel with the drop, and vetting reads them later.

Takeaway: Every file arrives with its own paper trail.
"""
    slide = _new(prs, 11, 9, "An acquisition record: what, from where, how checked", notes)
    add_bullets(slide, [
        "One record per package and metadata file",
        "What it is, and where it came from",
        "How it was checked: gpg, pinned key",
        "Which catalog commit asked for it",
    ], size=BULLET_PT)
    # Lines copied from the record text kept in P1-F1-S7/acquire-run-212-excerpts.md
    # (records/rpm/gitlab-runner-rpm--gitlab-runner-19.6.1-1.x86_64.rpm.json, job 760).
    add_terminal(slide, [
        '  "product_id": "gitlab-runner-rpm",',
        '  "nevra": "gitlab-runner-19.6.1-1.x86_64",',
        '  "acquired_at": "2026-11-26T16:20:58Z",',
        '  "size_bytes": 34197538,',
        '  "verification": {',
        '    "method": "gpg",',
        '    "result": "verified",',
        '    "key_id": "6ba75a4e",',
        '  "catalog_commit": "b51b63f8ee986db33b348a1ca7ea3bb460ca3097",',
    ], Box(V.left, V.top, V.width, 3.0), size=13,
        title="Acquisition record for the runner RPM (acquire job 760)")


def b12(prs) -> None:
    notes = """
This backs up slide 9 too. After each run, acquire commits a ledger of what it already sent. This one lists two pins and their sha256 hashes.
The next run reads the ledger and skips them, so only what changed crosses.
The ledger lives on a protected branch called sent, so nobody can quietly rewrite what was sent.

Takeaway: Only what changed crosses, so each run stays small.
"""
    slide = _new(prs, 12, 9, "Only what changed crosses", notes)
    add_bullets(slide, [
        "Acquire commits a ledger after each run",
        "It lists the pins and their sha256",
        "The next run skips what was sent",
        "Only what changed crosses",
        "The sent branch is protected",
    ], size=BULLET_PT)
    add_image(slide, _img("sent-ledger-rpm-inset.png"), V,
              caption="The sent ledger: two pins and their hashes")


def b13(prs) -> None:
    notes = """
This backs up slide 9 as well. OpenShift content follows the same path as everything else.
The screen is the acquire job. The mirror config is pinned by digest, and oc-mirror made 30 images in one archive of 4.91 GiB.
Later, in the approved store, OpenShift content always waits for a person to approve it. It uses the same drop, the same seal and the same crossing.

Takeaway: OpenShift gets no shortcut.
"""
    slide = _new(prs, 13, 9, "OpenShift content takes the same path", notes)
    add_bullets(slide, [
        "Pinned by digest, one operator",
        "30 images in one 4.91 GiB archive",
        "OpenShift always waits for approval",
        "Same drop, seal and crossing",
    ], size=BULLET_PT)
    add_image(slide, _img("acquire-ocp-job-log-inset.png"), V,
              caption="Acquire job: 30 images in one archive, by oc-mirror")


# ------------------------------------------------------------------ B14 to B19


def b14(prs) -> None:
    notes = """
This backs up slide 10. We tested a bad drop on purpose. A test deleted one file from a drop.
The intake record says rejected, with the reason MISSING_FILE. Nothing from that drop was loaded.
Then we sent the drop again. The second record says loaded, with no reasons. A duplicate is never a loss, so one re-send recovers it.

Takeaway: A bad drop is refused whole, and one re-send fixes it.
"""
    slide = _new(prs, 14, 10, "A bad drop is refused, then fixed with one resend", notes)
    add_bullets(slide, [
        "A test deleted one file from a drop",
        "Top: the first send, status rejected",
        "Reason: MISSING_FILE; nothing was loaded",
        "Bottom: one re-send, status loaded",
    ], size=BULLET_PT)
    add_image(slide, _img("intake-record-rejected-inset.png"), Box(V.left, V.top, V.width, 3.05))
    add_image(slide, _img("intake-record-resent-inset.png"), Box(V.left, V.top + 3.2, V.width, 1.4))


def b15(prs) -> None:
    notes = """
This backs up slide 11. EICAR is a harmless standard test file that antivirus tools treat as malware.
We put it in a drop on purpose. ClamAV found Eicar-Test-Signature, and the malware scan failed. The verdict is rejected, with the code MALWARE_FOUND.
The item is blocked, so it is not promoted.

Takeaway: Malware is caught and blocked inside vetting.
"""
    slide = _new(prs, 15, 11, "Malware is caught", notes)
    add_bullets(slide, [
        "EICAR is a harmless standard test file",
        "ClamAV found Eicar-Test-Signature",
        "The malware scan failed first",
        "Verdict: rejected, MALWARE_FOUND",
        "The item is blocked",
    ], size=BULLET_PT)
    add_image(slide, _img("eicar-verdict-malware-found-inset.png"), V,
              caption="The verdict file for the EICAR test item")


def b16(prs) -> None:
    notes = """
This backs up slide 11 too. Here a test file was added to a drop. The malware scan passed it, because the file is harmless.
But the catalog match failed, with the code NOT_IN_CATALOG. The record names no product that the catalog has.
The verdict is rejected. Passing one check is not enough. A file must pass them all.

Takeaway: If it is not in the catalog, it does not get in.
"""
    slide = _new(prs, 16, 11, "Anything not in the catalog is rejected", notes)
    add_bullets(slide, [
        "A test file was added to a drop",
        "The malware scan passed",
        "Catalog match failed: NOT_IN_CATALOG",
        "Passing one check is not enough",
        "Verdict: rejected",
    ], size=BULLET_PT)
    add_image(slide, _img("extra-verdict-not-in-catalog-inset.png"), Box(V.left + 0.29, V.top, 6.7, V.height),
              caption="The verdict for the extra file")


def b17(prs) -> None:
    notes = """
This backs up slide 11 as well. It is the reviewer page for one drop. A person reads it when a decision is needed.
It carries the SBOM, which is a parts list for the software. This drop has 277 components and no known vulnerabilities.
The page also names the scan database and how old it is. That tells the reviewer how fresh the check is.

Takeaway: One page gives the reviewer what they need to decide.
"""
    slide = _new(prs, 17, 11, "The reviewer page and the bill of materials", notes)
    add_bullets(slide, [
        "One page per drop",
        "SBOM: a parts list for the software",
        "277 components, 0 known vulnerabilities",
        "It names the scan database and its age",
    ], box=WIDE_BULLETS, size=BULLET_PT)
    add_image(slide, _img("reviewer-page-scan-db-inset.png"), Box(WIDE.left, 2.2, WIDE.width, 1.0),
              caption="Reviewer page: the scan database and its age")
    add_image(slide, _img("reviewer-page-sbom-inset.png"), Box(WIDE.left + 0.64, 3.4, 7.3, 2.75),
              caption="Reviewer page: the counts for the runner RPM")


def b18(prs) -> None:
    notes = """
This backs up slide 12. The promotion rules live in Git, not in someone's head.
Each decision record names the policy commit it used. This one counts 4 Critical and 36 High findings that have a fix, so a person had to approve it.
Changing a rule takes a merge request. The second picture shows a Developer on one. There is no Merge button. Only a Maintainer can merge.

Takeaway: Rules are in Git, and only the right person can change them.
"""
    slide = _new(prs, 18, 12, "The promotion rules, and who can change them", notes)
    add_bullets(slide, [
        "Promotion rules live in Git",
        "Only a Maintainer can merge a rule change",
        "Each decision record names the policy commit",
    ], size=BULLET_PT)
    add_image(slide, _img("promotion-decision-record-inset.png"), Box(V.left, V.top, V.width, 1.9),
              caption="Decision record: the policy commit and the 4 Critical findings")
    add_image(slide, _img("exception-mr-as-developer-inset.png"), Box(V.left, V.top + 2.1, V.width, 2.3),
              caption="The same change as a Developer: no Merge button")


def b19(prs) -> None:
    notes = """
This backs up slide 13. The runner was pinned at 19.6.0 on target A, but the catalog had moved to 19.6.1.
The manifests job turned red. It printed two PINNED_NOT_IN_CATALOG errors, one for each pin.
That is the point. The target's owner learns about the gap before any bundle is built, not after an install fails.

Takeaway: Red means a pinned version left the catalog.
"""
    slide = _new(prs, 19, 13, "Red means a pinned version left the catalog", notes)
    add_image(slide, _img("manifests-job-pinned-not-in-catalog.png"),
              Box(0.6, 2.1, 12.13, 3.25),
              caption="The manifests job on target A: two PINNED_NOT_IN_CATALOG errors")
    add_bullets(slide, [
        "Target A pins 19.6.0; the catalog has 19.6.1",
        "Two PINNED_NOT_IN_CATALOG errors turn the job red",
        "The owner learns before any bundle is built",
    ], box=Box(0.6, 5.4, 12.13, 1.45), size=BULLET_PT)


# ------------------------------------------------------------------ B20 to B23


def b20(prs) -> None:
    notes = """
This backs up slide 14. The closure check looks at every package we plan to ship. It asks whether all of that package's dependencies are in the set.
It checked 153 packages and found two missing. oniguruma was needed by jq, and tar was needed by gitlab-runner.
The bootc images already hold both. Package hosts do not, so the bundle needs them. We found this in the lab, before any media moved.

Takeaway: Missing dependencies are caught before the crossing, not after.
"""
    slide = _new(prs, 20, 14, "Missing dependencies are caught before the crossing", notes)
    add_bullets(slide, [
        "Closure: every dependency is in the set",
        "The bootc images already hold both",
        "Package hosts need them in the bundle",
        "Found in the lab, before any media moved",
    ], size=BULLET_PT)
    add_table(
        slide,
        ["The closure check", "Result"],
        [
            ["Packages checked", "153"],
            ["Missing (CLOSURE_MISSING)", "2"],
            ["oniguruma-6.9.9-7.el10.x86_64", "Needed by jq (almalinux-10-baseos)"],
            ["tar-2:1.35-13.el10_2.x86_64", "Needed by gitlab-runner (gitlab-runner-rpm)"],
        ],
        Box(V.left, V.top + 0.3, V.width, 3.8),
        col_widths=[3.4, 3.6],
    )
    _table_pt(slide, 16)


def b21(prs) -> None:
    notes = """
This backs up slide 14 too. A locked runner writes the bundle to the media. The log shows 279 files, 7.6 GB, then sha256sum passing and MEDIA OK.
The transfer record names the hash of the bundle manifest. The custody log uses the same hash, and its verify check passed.
So the same fingerprint follows the media from vetting to the target.

Takeaway: One hash ties the media's whole journey together.
"""
    slide = _new(prs, 21, 14, "The media's chain of custody", notes)
    add_bullets(slide, [
        "A locked runner writes the media",
        "279 files, 7.6 GB, checked with sha256sum",
        "MEDIA OK in 18 seconds",
        "The transfer record names the manifest hash",
        "The custody log uses the same hash",
    ], size=BULLET_PT)
    add_image(slide, _img("write-media-job-log-inset.png"), Box(V.left, V.top, V.width, 2.8),
              caption="Write-media log: 279 files, checksum passed, MEDIA OK")
    add_image(slide, _img("transfer-record-inset.png"), Box(V.left, V.top + 3.0, 6.9, 1.65),
              caption="The transfer record")


def b22(prs) -> None:
    notes = """
This backs up slide 15. We changed one byte on the media, on purpose.
The import refused it before it wrote anything. The error is HASH_MISMATCH, and the store was the same before and after.
We ran a similar test on the OpenShift archive. A changed isc.yaml gives OCP_HASH_MISMATCH.

Takeaway: A single changed byte stops the import.
"""
    slide = _new(prs, 22, 15, "One changed byte, and the import refuses it", notes)
    add_bullets(slide, [
        "One byte was changed on the media",
        "Import refuses before writing anything",
        "Error code: HASH_MISMATCH",
        "The store is the same before and after",
        "A changed isc.yaml gives OCP_HASH_MISMATCH",
    ], size=BULLET_PT)
    add_image(slide, _img("negative-hash-mismatch-inset.png"), V,
              caption="The import on tgta-import01 refuses the changed byte")


def b23(prs) -> None:
    notes = """
This backs up slide 15 too. It shows the image hosts. A bootc host can roll back to its older image.
In this run, the rollback task changed the host, and it rebooted into the older image. A check then confirmed that no pull happened.
The recap shows 25 tasks ok, 2 changed, and none failed. After that we upgraded again from the local store, with no pull.

Takeaway: Image hosts upgrade and roll back with no new download.
"""
    slide = _new(prs, 23, 15, "Image hosts upgrade and roll back", notes)
    add_bullets(slide, [
        "A rollback boots the older image",
        "No pull happens after the rollback",
        "The next upgrade uses the local store, no pull",
        "The pilot ends on the newer image, tracking :stable",
    ], box=Box(0.6, 2.1, 12.1, 2.0), size=BULLET_PT)
    # Lines copied from the record P1-F8-S3/03-rollback-and-upgrade-again.txt.
    add_terminal(slide, [
        "TASK [Roll back] ***************************************************************",
        "changed: [tgta-pilot02]",
        "TASK [Reboot into the older image] *********************************************",
        "changed: [tgta-pilot02]",
        "TASK [No pull happened after the rollback] *************************************",
        "ok: [tgta-pilot02]",
        "PLAY RECAP *********************************************************************",
        "tgta-pilot02               : ok=25   changed=2    unreachable=0    failed=0    skipped=2    rescued=0    ignored=0",
    ], Box(0.6, 4.2, 12.1, 2.65), size=12,
        title="tgta-pilot02, the rollback run")


# ------------------------------------------------------------------ B24 to B28


def b24(prs) -> None:
    notes = """
This backs up slide 16. The Gate 1 walk follows one installed file back to the vendor, in 16 links.
L1 to L8 walk the package host: host, store, import, lock, manifest, vetting, acquire and key. B1 to B8 walk the image host the same way.
On the third walk, all 16 passed. The result line says TRACE OK, 16 of 16.

Takeaway: Every link between a file and its vendor is checked.
"""
    slide = _new(prs, 24, 16, "The 16 links, one by one", notes)
    # The same eight names as core slide 16, so the two slides agree.
    steps = ["Host", "Store", "Import", "Lock", "Manifest", "Vetting", "Acquire", "Key"]
    links = [f"L{i} {name}" for i, name in enumerate(steps, start=1)]
    links += [f"B{i} {name}" for i, name in enumerate(steps, start=1)]
    diagrams.trace_chain(slide, Box(0.6, 2.05, CONTENT_W_IN, 3.7), links)
    add_bullets(slide, [
        "L1 to L8 walk the package host",
        "B1 to B8 walk the image host",
    ], box=Box(0.6, 5.95, 12.1, 1.0), size=BULLET_PT)


def b25(prs) -> None:
    notes = """
This backs up slide 16. It is the honest list of what Gate 1 does not prove yet.
The chain is unsigned, so every pass means a hash matched, not that someone signed it. Approvals are not enforced. A pilot repo picks its bundle by time, not by hash.
The walk used admin access, and the bundle does not carry acquisition records yet.
Phase 2 fixes each of these, and I have drafted stories for them.

Takeaway: Gate 1 proves the path works. Phase 2 makes it trustworthy.
"""
    slide = _new(prs, 25, 16, "What Gate 1 doesn't prove yet", notes)
    add_table(
        slide,
        ["Not proven yet", "How Phase 2 fixes it"],
        [
            ["The chain is unsigned: a PASS means a hash matched",
             "Signed records and signed bundles"],
            ["Approvals are not enforced: MR !15 merged with none",
             "Required approvals on the lock (draft story)"],
            ["The pilot repo picks a bundle by time, not hash",
             "The repo file names the bundle's own path (draft story)"],
            ["The walk used admin access", "A read-only auditor account (draft story)"],
            ["The bundle lacks the acquisition records",
             "The bundle carries each record (draft story)"],
        ],
        Box(FULL_BOX.left, FULL_BOX.top, FULL_BOX.width, 4.2),
        col_widths=[3.2, 2.8],
    )
    _table_pt(slide, 16)


def b26(prs) -> None:
    notes = """
This backs up slide 17. In production, acquiring and vetting would run weekly, not daily.
That keeps a set of vetted patches ready, and the team cuts a release when they choose to.
The lab's nightly run is only for testing the proof of concept. A catalog merge also starts vetting, about 7 seconds later.

Takeaway: Fetch and vet on a rhythm, and release when ready.
"""
    slide = _new(prs, 26, 17, "Cadence: fetch and vet weekly, release when ready", notes)
    add_bullets(slide, [
        "Production acquires and vets weekly",
        "Vetted patches wait, ready to bundle",
        "The team cuts a release when ready",
        "The lab runs nightly to test the PoC",
        "A catalog merge also starts a run",
    ], size=BULLET_PT)
    diagrams.cadence(slide, V)


def b27(prs) -> None:
    notes = """
This backs up slide 19. Each row is one of the eight steps, with its feature and the stories we built.
A story is a small piece of work, and each one finished with a screenshot.
Steps 3 and 7 also use the lab feature, P1-F0, which built the hosts and the media.
In all, that makes 50 stories.

Takeaway: Eight steps, 50 small stories, and every one is done.
"""
    slide = _new(prs, 27, 19, "The eight steps, feature by feature", notes)
    add_table(
        slide,
        ["Step", "Feature", "Stories", "What was built"],
        [
            ["1", "P1-F1 Control plane", "S0 to S9",
             "Catalog and CI checks, GitLab CE, target manifest, a bot"],
            ["2", "P1-F2 DMZ acquire", "S0 to S9",
             "acquire01, RPMs, images, raw files, OpenShift, change-only"],
            ["3", "P1-F3 Crossing 1, with P1-F0", "S1 to S2",
             "Write-only intake, quarantine, verify and load"],
            ["4", "P1-F4 Vet", "S1 to S7",
             "Signatures, malware, catalog match, SBOMs, policy"],
            ["5", "P1-F5 Promote", "S1 to S2", "The approved store, OpenShift content approved"],
            ["6", "P1-F6 Bundle build", "S1 to S4",
             "Resolve the manifest, full bundle, media, OpenShift archive"],
            ["7", "P1-F7 Import, with P1-F0", "S1 to S2", "A local store and an all-or-nothing import"],
            ["8", "P1-F8 Pilots patched", "S1 to S5",
             "dnf pilot, image pull, bootc pilot, OpenShift, the trace"],
        ],
        FULL_BOX,
        col_widths=[0.5, 2.6, 1.1, 5.9],
    )


def b28(prs) -> None:
    notes = """
This backs up slide 19 too. These are the numbers. 80 pull requests merged. 50 Phase 1 stories done. 8 virtual machines on one PC.
The bundle has 279 files and is 7.6 GB. Vetting starts 7 seconds after a catalog merge. Before, a drop could wait up to an hour.
I counted these on 30 November 2026, so recount before a later talk.

Takeaway: This is a lot of real work, done in a small lab.
"""
    slide = _new(prs, 28, 19, "By the numbers", notes)
    diagrams.stat_tiles(slide, Box(FULL_BOX.left, FULL_BOX.top, FULL_BOX.width, 4.0), [
        (str(PRS_MERGED), "pull requests merged"),
        (str(STORIES_DONE), "Phase 1 stories done"),
        (str(LAB_VMS), "lab VMs on one PC"),
        (str(BUNDLE_FILES), f"files in the bundle, {BUNDLE_SIZE}"),
        (f"{MERGE_TO_VETTING_S} s", "from a merge to vetting start"),
    ])
    foot = _textbox(slide, Box(FULL_BOX.left, 6.25, FULL_BOX.width, 0.6), "footnote")
    run = foot.text_frame.paragraphs[0].add_run()
    run.text = (f"Counted {CHECKED_ON}. Sources: GitHub, the project board, "
                "the lab inventory and the bundle record.")
    _style_run(run, 14, COLORS["muted"])


# ------------------------------------------------------------------ B29 and B30


def b29(prs) -> None:
    notes = """
These are lessons from building it. Each row is something the lab found, and what we did about it.
The biggest one: rpm -K alone passed altered bytes, so acquire adds its own hash check. Published container ports skipped the firewall, so a rule table closes them.
Each fix came from a real test, not from guessing.
This slide supports no single core slide, so use it whenever someone asks about surprises.

Takeaway: Testing the real thing found problems that reading the docs did not.
"""
    slide = _new(prs, 29, None, "What the lab taught us", notes)
    add_table(
        slide,
        ["What we found", "What we did"],
        [
            ["rpm -K passed a package with bytes flipped at 1500, 5000 and 20000",
             "Acquire adds its own hash check"],
            ["Published container ports skipped firewalld", "An nftables table closes them"],
            ["A DMZ job could reach Nexus's API on port 443",
             "The front door refuses DMZ addresses"],
            ["The closure check found oniguruma and tar missing",
             "Caught before any media moved"],
            ["An upgrade to an image bootc already holds pulls nothing",
             "The playbook checks the journal for a real pull"],
            ["Nexus enforcement was stricter than its docs said",
             "We test the limits instead of trusting the docs"],
        ],
        Box(FULL_BOX.left, FULL_BOX.top, FULL_BOX.width, 4.5),
        col_widths=[3.4, 2.6],
    )
    _table_pt(slide, 16)


def b30(prs) -> None:
    notes = """
This is a glossary for anyone new to the terms. The zone names, like DMZ and vetting enclave, come first. Then come the things we move, like drops, bundles and hashes.
I keep each definition to one line.
If a word on a slide is unclear, come back here. No term is too basic to ask about.

Takeaway: Plain words first, and jargon second.
"""
    slide = _new(prs, 30, None, "Glossary", notes)
    add_table(
        slide,
        ["Term", "What it means"],
        [
            ["DMZ", "A zone that can reach the internet. We never trust it."],
            ["Air gap", "No network path from the system to the internet. Content moves by media."],
            ["Vetting enclave", "The zone with no internet, where we check everything again."],
            ["Hash or digest", "A fingerprint of a file. Change one byte and it changes."],
            ["SBOM", "Software bill of materials: a parts list for a piece of software."],
            ["Drop", "One sealed set of files that acquire sends across Crossing 1."],
            ["Quarantine", "A holding store where a drop waits until it passes every check."],
            ["Bundle", "One sealed package of approved files, built for one target."],
            ["Closure", "Every dependency a package needs is in the set."],
            ["Pin", "Fixing an item to one exact version or digest."],
            ["bootc", "Image-based updates: the host boots a whole new image and can roll back."],
        ],
        Box(FULL_BOX.left, FULL_BOX.top, FULL_BOX.width, 4.7),
        col_widths=[1.5, 8.5],
    )
    _table_pt(slide, 15)


SLIDES = [
    b01, b02, b03, b04, b05, b06, b07, b08, b09, b10,
    b11, b12, b13, b14, b15, b16, b17, b18, b19, b20,
    b21, b22, b23, b24, b25, b26, b27, b28, b29, b30,
]


def build_backup(prs) -> None:
    """Add the divider, then backup slides B1 to B30."""
    divider(prs)
    for build in SLIDES:
        build(prs)
