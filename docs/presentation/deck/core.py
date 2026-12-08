"""The 20 core slides, with their speaker notes (Joe's voice track).

Each slide function takes the presentation and adds one slide. Headlines, bullets,
visuals and takeaways come from the design spec's "Core slides". The notes are written
for a 1-year engineer: short sentences, jargon spelled out.
"""
from pathlib import Path

from pptx.util import Inches, Pt

from deck import diagrams
from deck.primitives import (
    _style_run,
    _textbox,
    add_bullets,
    add_callout,
    add_image,
    add_journey_bar,
    add_slide,
    add_table,
    add_terminal,
)
from deck.theme import (
    COLORS,
    FONT,
    FONT_SEMIBOLD,
    BULLETS_BOX,
    FULL_BOX,
    MARGIN_IN,
    CONTENT_W_IN,
    VISUAL_BOX,
    Box,
)

IMG = Path(__file__).resolve().parent.parent / "img"

ACT_WHY = "Why"
ACT_HOW = "How it works"
ACT_FOLLOW = "Follow one update"
ACT_MATTERS = "Why it matters"

V = VISUAL_BOX
BULLET_PT = 20  # one bullet size across the core slides


def _img(name: str) -> Path:
    return IMG / name


def _new(prs, n: int, headline: str, notes: str, act: str | None, stop: int | None = None):
    """A slide with its skeleton, notes and (for slides 8 to 15) the journey bar."""
    slide = add_slide(prs, headline=headline, notes=notes.strip(), act=act, number=str(n))
    if stop is not None:
        add_journey_bar(slide, stop)
    return slide


# ------------------------------------------------------------------ Act 1: Why


def slide_01(prs) -> None:
    notes = """
Thanks for making time. I want to show you what we built, and why I think it changes how we patch.

This is the Phase 1 proof of concept. It is a path that brings software into systems that are cut off from the internet.
The path starts with the vendors on the left. Software passes through the DMZ, a zone that can touch the internet.
Then it passes through the vetting enclave, a separate zone with no internet, where we check everything again. Last, it reaches each target.
Two crossings control how content moves in.

Here is what I want you to remember. Everything you will see ran for real in our lab. Every screenshot is from the lab, not a mock-up.
In about 25 minutes I will show you today's problem, the idea, one real update from start to finish, and a plan to build it.

Takeaway: This is real and working, not a slide-ware idea.
"""
    slide = _new(prs, 1, "One path in: patching isolated systems, safely and at scale", notes,
                 act=None)
    # Make the headline a large title and move the rule below it.
    head = next(s for s in slide.shapes if s.name == "headline")
    head.top, head.height = Inches(0.7), Inches(1.7)
    head.text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    rule = next(s for s in slide.shapes if s.name == "accent-rule")
    rule.top = Inches(2.5)

    sub = _textbox(slide, Box(MARGIN_IN, 2.7, CONTENT_W_IN, 0.55), "subtitle")
    run = sub.text_frame.paragraphs[0].add_run()
    run.text = "Phase 1 proof of concept, built and proven in a lab"
    _style_run(run, 24, COLORS["ink"])
    who = _textbox(slide, Box(MARGIN_IN, 3.25, CONTENT_W_IN, 0.4), "presenter")
    run = who.text_frame.paragraphs[0].add_run()
    run.text = "Joe"
    _style_run(run, 18, COLORS["muted"], FONT_SEMIBOLD)

    diagrams.whole_path(slide, Box(MARGIN_IN, 3.8, CONTENT_W_IN, 3.05))


def slide_02(prs) -> None:
    notes = """
Here is how it works today. Someone downloads what we need, often onto a USB drive. Then they carry it to a target.
Then they do it again for the next target, and the next. Six targets means six rounds of the same work.

Three things could go wrong. First, a package or a dependency could be missed.
A dependency is another package that the first one needs. We might only find out on the far side, when the install fails.
Second, bad content could ride along, and nobody would notice. Third, antivirus is the only check we have.

I'm not saying any of this has hurt us. I'm saying the manual way leaves these doors open.
It also costs us time on every single target.

Takeaway: The manual way costs us time on every target, and it leaves risks open.
"""
    slide = _new(prs, 2, "Patching by hand doesn't scale, and it's hard to trust", notes, ACT_WHY)
    add_bullets(slide, [
        "Pulled by hand, one item at a time",
        "Easy to miss a package or dependency",
        "Bad content could slip in unnoticed",
        "Antivirus is the only check",
        "Every target repeats the work",
    ], size=BULLET_PT)
    diagrams.manual_today(slide, V)


def slide_03(prs) -> None:
    notes = """
Now let's flip it around. We decide in one place what we run. That is a list in Git, and people review it.
A pipeline, which is a set of automated jobs, fetches those items the same way every time.
We check them once, inside, and every target benefits from that one check.
Each target then gets a bundle with only its own software.

Look at the picture. One pipeline feeds one approved store. Today the store feeds Target A.
Later it can feed five more targets and several lab builds, from the same copy.
Nothing is fetched or vetted again for another target.
And every file can be traced back to the vendor who made it. That matters when someone asks where a file came from.
It is the same work, done once, and shared.

Takeaway: The hard work happens once, and every target shares it.
"""
    slide = _new(prs, 3, "Fetch once, vet once, deliver to every target", notes, ACT_WHY)
    add_bullets(slide, [
        "One reviewed list of what we run",
        "One automated way in",
        "One vetting step serves everyone",
        "Each target gets only what it runs",
        "Every file traces back to its vendor",
    ], size=BULLET_PT)
    diagrams.fan_out(slide, V, future_dashed=False)


def slide_04(prs) -> None:
    notes = """
We plan to build this in three phases.

Phase 1 is Foundation. It is a working path, and we proved it in the lab. It is already far better than what we do now.
Phase 2 is Trust. It adds signing keys, so bundles are signed and imports fail closed.
Fail closed means that if a check cannot pass, the import stops instead of carrying on.
Phase 3 is Automate. It adds policy gates and bundles that carry only what changed.

Each phase ends at a gate. A gate is a test we must pass before we move on. Gate 3 is the last one, at the end of Phase 3, and it needs SLSA Build L3.
We are standing at Gate 1 today. Each phase is useful on its own, so we can stop and enjoy the win at any point.
Today I am only talking about Phase 1.

Takeaway: We don't need all three phases to get the big win.
"""
    slide = _new(prs, 4, "Phase 1 already beats today; Phases 2 and 3 harden it", notes, ACT_WHY)
    add_bullets(slide, [
        "Phase 1, Foundation: the working path, proven",
        "Phase 2, Trust: signed bundles, imports fail closed",
        "Phase 3, Automate: policy gates, change-only bundles",
        "Each phase is usable on its own",
        "Today is all about Phase 1",
    ], size=BULLET_PT)
    diagrams.phases(slide, V, here=1, gate_here=1)


# ------------------------------------------------------------ Act 2: How it works


def slide_05(prs) -> None:
    notes = """
Let's look at how the path is laid out. There are three zones.

The DMZ touches the internet, so we never trust it. It fetches content, and it holds no signing keys.
The vetting enclave has no internet at all. Each target is isolated too.

Content moves between the zones through two crossings, and only one way.
Crossing 1 is a firewall with one narrow door. The DMZ can push files in, but it cannot read anything back.
Crossing 2 is one-way media, such as a drive, built for each target.

That is how we keep the internet-facing side from reaching inward.
The DMZ holds no signing keys. If it were ever compromised, it could not vouch for bad content. It could only push files through one door.

Takeaway: Content moves inward only, and the internet-facing side is never trusted.
"""
    slide = _new(prs, 5, "Three zones, two one-way crossings", notes, ACT_HOW)
    add_bullets(slide, [
        "DMZ fetches; holds no signing keys",
        "Vetting enclave has no internet",
        "Each target is isolated",
        "Crossing 1: push to a write-only door",
        "Crossing 2: one-way media per target",
    ], size=BULLET_PT)
    diagrams.zones(slide, V)


def slide_06(prs) -> None:
    notes = """
This is the core idea of the whole design. No stage trusts the one before it.

The DMZ checks the vendor's signature. A signature is a stamp that shows who made a file.
When the drop arrives, intake checks the DMZ's seal against every file.
Vetting then checks again, inside, and it does not take the DMZ's word for anything.
Promotion copies content into the approved store, then reads back every hash. A hash is a fingerprint of a file.
Last, the target checks the bundle before it loads anything.

Why bother? If the DMZ were compromised, it could not vouch for bad content.
Vetting re-checks it against our own reviewed list. A problem at one stage cannot sneak past the next.
If you only remember one idea from today, I would pick this one.

Takeaway: A compromise at one stage can't sneak content past the next.
"""
    slide = _new(prs, 6, "No stage trusts the one before it", notes, ACT_HOW)
    add_bullets(slide, [
        "DMZ checks the vendor's signature",
        "Intake checks the DMZ's seal",
        "Vetting checks again, inside",
        "Promotion reads back every hash",
        "Target checks the bundle before loading",
    ], size=BULLET_PT)
    diagrams.gates(slide, V)


# --------------------------------------------------------- Act 3: Follow one update


def slide_07(prs) -> None:
    notes = """
Enough theory. Let's follow one real update through the path.

GitLab released version 19.6.2 of GitLab EE, the GitLab server product. Our catalog held 19.6.1.
The update comes as two things: an RPM package and a container image. We will follow both from the vendor to target A, the first target in our lab.

There are eight stops, and you can see them here. On the next slides, a small bar at the top shows where we are.
At every stop, a person or a written rule decides before anything moves on.

Every screenshot comes from one day, December 4. We took each one live, as it happened.
I will also tell you where we chose to stop short, and why.

Takeaway: A concrete example makes the whole path easy to follow.
"""
    slide = _new(prs, 7, "Follow one real update: GitLab EE 19.6.1 to 19.6.2", notes,
                 ACT_FOLLOW)
    add_bullets(slide, [
        "A real vendor update, found by a bot",
        "Eight stops, from vendor to target A",
        "People decide at every merge",
        "Every screenshot is from December 4",
    ], size=BULLET_PT)
    diagrams.journey(slide, V)


def slide_08(prs) -> None:
    notes = """
Stop 1 is the catalog. A bot finds the update, but a person decides.

Renovate is a bot that runs once a day on the DMZ's GitLab. It found GitLab EE 19.6.2 and opened a merge request for each catalog entry.
A merge request is a proposed change that people review.

This is merge request 43, for the RPM. Look at the red and green lines. The version moves from 19.6.1 to 19.6.2, and the size changes with it.
A finisher job measured that size. Nobody typed it.

The finisher also left a note. It lists what a person still checks: the support end date, the licence and the signing key. A bot cannot see those.
Renovate never merges its own requests. The pipeline checks the catalog, and then the merge waits for a person.

Takeaway: Nobody watches vendor sites any more, and every change is a reviewed merge request.
"""
    slide = _new(prs, 8, "A bot proposes the change; a person reviews it", notes,
                 ACT_FOLLOW, stop=1)
    add_bullets(slide, [
        "Renovate checks daily, opens merge requests",
        "A finisher job measures the size",
        "A note lists what a person checks",
        "A person merges; the bot never does",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-mr43-changes-inset.png"), Box(V.left, V.top, V.width, 3.55),
              caption="Merge request !43: new version, new measured size")
    add_callout(slide, "The finisher's note: a person still checks support end date, "
                "licence and signing key",
                Box(V.left + 0.3, V.top + 3.7, V.width - 0.6, 0.85), color="target")


def slide_09(prs) -> None:
    notes = """
Stop 2 is the DMZ. Merging the change starts the acquire pipeline. That was pipeline 335.

Every job runs in a fresh container, so nothing is left over from an earlier run.
The RPM job is called acquire-rpm, and this is its log. It downloads GitLab EE 19.6.2, checks the vendor's signature, and seals a drop.
A drop is a folder of files plus a list of their hashes.

Look at the two SKIP lines above the seal. The old runner packages were already sent, so the ledger skips them. Nothing is sent twice.

The image took a second run, number 236. It pulled the image by its digest, 1.44 GiB, and sealed its own drop.
The vendor does not sign this image, so the digest pin is our proof.

Nobody downloads by hand. The same steps run the same way every time.

Takeaway: No more hand downloads, and nothing forgotten.
"""
    slide = _new(prs, 9, "The DMZ fetches it the same way, every time", notes,
                 ACT_FOLLOW, stop=2)
    add_bullets(slide, [
        "The merge starts the pipeline",
        "Fresh container for every job",
        "RPM: vendor signature checked",
        "Image: pulled by digest, sealed",
        "Already-sent items are skipped",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-acquire-rpm-log-inset.png"), V,
              caption="acquire-rpm: signature verified, drop 235 sealed")


def slide_10(prs) -> None:
    notes = """
Stop 3 is the first crossing. The DMZ pushes the drop through one door. At that door it can only add files.
It cannot read or change anything. The firewall allows that one flow and nothing else.

On top you can see the intake area in Nexus, our file store. Three sealed drops are waiting there: the catalog, the vendor feeds and the RPM.
Nothing inside trusts them yet.

Inside, an intake job runs on a schedule. It checks each file against the seal.
It also checks that no extra file is present, and that the drop came from the DMZ's sender.
If one file is wrong or missing, the whole drop is refused. The log below shows all three drops loaded.

The RPM drop then waits in quarantine, which is a holding area. Nothing installs from quarantine.

Takeaway: Content enters through one narrow, checked door.
"""
    slide = _new(prs, 10, "One write-only door, and it's the whole drop or nothing", notes,
                 ACT_FOLLOW, stop=3)
    add_bullets(slide, [
        "The DMZ can add files, never read",
        "Firewall allows that one flow",
        "Every file must match the seal",
        "One bad file rejects the drop",
        "Lands in quarantine, not in use",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-intake-raw-inset.png"), Box(V.left, V.top, V.width, 1.95),
              caption="Three sealed drops wait in the intake area")
    add_image(slide, _img("s5-intake-drop-log-inset.png"),
              Box(V.left, V.top + 2.1, V.width, 2.65),
              caption="Intake log: all three drops loaded")


def slide_11(prs) -> None:
    notes = """
Stop 4 is vetting, and this is where we go well beyond antivirus. Vetting does not take the DMZ's word for anything.

First, the vetting side reviews the catalog change again. This is import merge request 48, the same 19.6.1 to 19.6.2 change, now on the inside.
Merging it starts vetting.

Vetting re-checks the vendor's signature, using the key pinned in our catalog. It scans for malware with ClamAV.
It checks each file against our reviewed catalog. It lists every part of the software in a bill of materials and scans that list for known vulnerabilities.
It also scans images for secrets.

This is the log for the RPM drop. One file passed. Two were not checkable, because they are repo metadata files with no vendor signature.
The last line says three items wait for a person.

Takeaway: Every file is checked inside, by us, many ways.
"""
    slide = _new(prs, 11, "Checked again inside, well beyond antivirus", notes,
                 ACT_FOLLOW, stop=4)
    add_bullets(slide, [
        "Vendor signature, re-checked",
        "Malware scan (ClamAV)",
        "Must match our reviewed catalog",
        "Software bill of materials and vulnerability scan",
        "Secret scan",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-import-mr48-inset.png"), Box(V.left, V.top, V.width, 2.25),
              caption="Import MR !48: the inside reviews the DMZ's change again")
    add_image(slide, _img("s5-vet-drops-rpm-inset.png"),
              Box(V.left, V.top + 2.35, V.width, 2.4),
              caption="vet-drops: the RPM drop is 1 passed, 0 rejected")


def slide_12(prs) -> None:
    notes = """
Stop 5 is promotion. Rules written down in Git decide what happens next. Most items pass the rules and promote on their own.
If a finding is Critical or High and a fix exists, a person has to approve it.

Here the RPM waits for a person. Its record lists 35 Critical and 549 High findings with a fix. They sit in libraries bundled inside the package. The last version had 37 and 509.
A person approved it in the next job. The job checks who clicked against a file in Git, and only that one item moved.

The container image waited too. Its reasons were 17 Critical, 107 fixable High, 21 secret hits, and one large layer the scanner could not fully check.
The secret hits are built-in SSH host keys and test strings.
Joe approved the image as is, for the lab only, so we could finish this walk. That is the point: the rules stopped it, and a named person decided.

Takeaway: People spend time only where judgment is needed.
"""
    slide = _new(prs, 12, "Rules handle the routine; people decide the risky items", notes,
                 ACT_FOLLOW, stop=5)
    add_bullets(slide, [
        "Rules in Git decide what waits",
        "Fixable Critical or High needs a person",
        "RPM: a person approved it at 13:58",
        "Image: Joe approved it, lab only",
        "Only the approved item moves",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-promote-auto-rpm-inset.png"), Box(V.left, V.top, V.width, 1.95),
              caption="promote-auto: the RPM needs a person")
    add_image(slide, _img("s5-approve-rpm-log-inset.png"),
              Box(V.left, V.top + 2.05, V.width, 1.3),
              caption="approve-promotion: the RPM is promoted")
    add_callout(slide, "RPM findings with a fix: 35 Critical, 549 High (19.6.1 had 37 and 509)",
                Box(V.left + 0.3, V.top + 3.55, V.width - 0.6, 0.85), color="danger")


def slide_13(prs) -> None:
    notes = """
Stop 6 is the target's lock. After something is approved, a bot checks each target's manifest. A manifest is the list of what that target wants.
Where something changed, the bot opens a merge request with a lock file for that target.

Here the bot ran after the approval and found nothing to change. GitLab EE was not in target A's manifest yet, so there was nothing to lock.
So the target's owner opened merge request 19. It adds the RPM and the image. The lock lists exact versions, file hashes and the commits it was built from.

Here is the honest gap. Today the bot cannot add a new product for an owner. We built this lock by hand, with the bot's own resolver code.
Issue 223 fixes that, and it is planned for Phase 1.

The safety net still held. The check-lock job re-resolves every entry, hand-built or not. It passed in 3 seconds. Then a person merged it.

Takeaway: Each target team stays in control of what reaches them.
"""
    slide = _new(prs, 13, "The target's owner decides what ships, and the lock is checked",
                 notes, ACT_FOLLOW, stop=6)
    add_bullets(slide, [
        "Bot found nothing to lock for GitLab EE",
        "Owner's merge request adds the RPM and image",
        "check-lock re-resolves every entry",
        "A person merged it; nothing ships before",
        "Gap: new products need a hand-built lock",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-lock-mr19-entry-inset.png"), Box(V.left, V.top, V.width, 3.0),
              caption="MR !19: the lock entry for the GitLab EE RPM")
    add_image(slide, _img("s5-check-lock-log-inset.png"),
              Box(V.left, V.top + 3.1, V.width, 1.65),
              caption="check-lock: commits match the lock; job succeeded")


def slide_14(prs) -> None:
    notes = """
Stop 7 builds the bundle. After the lock merged, a person pressed the build button for target A.

The bundle is built from the merged lock file, and it holds only what that target's lock names. This one is target-a-2026.12-1.
This is the top of the bundle's own page. It lists the commits it was built from: the lock, the catalog and the approved index. It also names release pipeline 1456.

Before the bundle is sealed, the build proves the target can install every package with nothing else.
That is the missing-dependency problem again, caught before the crossing, not after.

Then the bundle is written to media. The log shows 293 files and 10.3 GB, and sha256sum passing on the media.
A custody log records every move. The first write try failed on a missing variable before it touched the media, so we ran it again.

Takeaway: A bundle arrives complete, or it doesn't leave.
"""
    slide = _new(prs, 14, "Each target gets exactly what it runs, complete", notes,
                 ACT_FOLLOW, stop=7)
    add_bullets(slide, [
        "Built from the merged lock file",
        "Every hash checked again",
        "Proves every dependency is included",
        "Written to media, then checked",
        "Custody log for every move",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-bundle-built-from-inset.png"), Box(V.left, V.top, V.width, 3.3),
              caption="The bundle's own page: what it was built from")
    add_image(slide, _img("s5-write-media-log-inset.png"),
              Box(V.left, V.top + 3.4, V.width, 1.35),
              caption="write-media: 293 files, checksum passed")


def slide_15(prs) -> None:
    notes = """
Stop 8 is the target. The import runs on the target's side. This is the terminal on tgta-import01.

It verifies the bundle first. Then it loads it, checks that every dependency is there, and commits. It is all or nothing.
The counts are 293 files, 5 repos, 118 RPMs and 4 images. It took 12 minutes.
In the full log, one curl error line appears. It was one readiness try while the web server restarted. The next line says the server serves the new alias.

Then the pilots. Pilot 1 fetched the 19.6.2 RPM from target A's local store. Its hash matches the vetting record, and the vendor signature checks out.
Pilot 2 inspected the image in target A's registry. Its digest matches the lock.

We did not upgrade the pilots. That was Joe's lab-only choice. Normal patching is dnf upgrade for packages and bootc upgrade for images, so admins learn nothing new.

Takeaway: Nothing new for the target's admins to learn.
"""
    slide = _new(prs, 15, "Target A imports it, and the pilots verify it", notes, ACT_FOLLOW,
                 stop=8)
    add_bullets(slide, [
        "Import checks all 293 files first",
        "All or nothing, then served locally",
        "Pilots check the RPM and the image",
        "Hash and digest match the records",
        "Pilots not upgraded: Joe's lab-only choice",
    ], size=BULLET_PT)
    add_image(slide, _img("s5-import-terminal-inset.png"), Box(V.left, V.top, V.width, 2.2),
              caption="Import on tgta-import01: checked, loaded, committed")
    add_terminal(slide, [
        "tgta-pilot01  dnf download gitlab-ee-19.6.2 (1121870553 bytes)",
        "sha256sum = vetted record  e587f097aa9d…e1555d",
        "rpmkeys --checksig: digests signatures OK",
        "rpm -q gitlab-ee: package gitlab-ee is not installed",
        "tgta-pilot02  skopeo digest = lock digest",
        "sha256:2ab3607fab50…c2d714  (9 layers)",
    ], Box(V.left, V.top + 2.35, V.width, 2.4), size=12,
        title="Pilots, December 4, nothing installed")


def slide_16(prs) -> None:
    notes = """
Here is the payoff. We picked one file on a patched server, /usr/sbin/nginx, and walked it back to the vendor.

The walk has eight links for a package host. It checks who owns the file, the store copy, the import and the lock.
Then it checks the merge request, the vetting record, the acquisition record and the vendor's key.
A second walk of eight links does the same for an image host. All 16 links passed, on both kinds of server.

We also ran a test that should fail, on a file no package owns. It stopped at the first link, as it should.

One honest limit. The chain is not signed yet. Phase 2 adds that.
If an auditor or a security team asks where something came from, we can show them. This is our Gate 1 test.

Takeaway: We can prove where everything came from.
"""
    slide = _new(prs, 16, "Any installed file traces back to its vendor", notes, ACT_FOLLOW)
    add_bullets(slide, [
        "16 of 16 links pass",
        "File, package, bundle, approval, vetting, vendor",
        "Proven on both the dnf and bootc pilots",
        "This is our Gate 1 test",
    ], box=BULLETS_BOX._replace(height=2.65), size=BULLET_PT)
    diagrams.trace_chain(slide, Box(V.left, V.top, V.width, 2.65), [
        "L1 Host", "L2 Store", "L3 Import", "L4 Lock",
        "L5 Manifest", "L6 Vetting", "L7 Acquire", "L8 Key",
    ])
    add_terminal(slide, [
        "PASS L1 host  /usr/sbin/nginx is owned by nginx-core-2:1.26.3-16.el10_3.3.alma.1.x86_64.",
        "PASS L2 store  The copy from target-a-2026.11-3 has the installed header digest …",
        "PASS L4 lock  The bundle is sealed. bundle_manifest_sha256 9f4dea1a77e1 matches …",
        "PASS L6 vetting  The bundle copy (sha256 fc1553512bb0, on its BUNDLE-MANIFEST line) …",
        "PASS L8 key  method gpg, result verified. The catalog entry almalinux-10-appstream …",
        "TRACE OK 16/16 links  unsigned chain (Phase 1)",
    ], Box(MARGIN_IN, V.top + 2.75, CONTENT_W_IN, 2.0), size=13,
        title="Gate 1 walk, 2026-11-30: five of the eight links shown, then the result")


# --------------------------------------------------------- Act 4: Why it matters


def slide_17(prs) -> None:
    notes = """
We proved this on one target. Now imagine five more, and every lab environment we stand up.

Look at the dashed boxes. Target A is solid, because it is proven. The others are next.
They all reuse the same fetching, the same vetting and the same approvals.

A new target needs a manifest, which is its own list of what it runs. It also needs a store and some media.
A lab build is just another manifest.
When we fix something once, the fix reaches every target that runs it. And every target gets the same kind of evidence.

So each new target adds a short list and a bundle. It does not add a new process.
That is why the cost drops with every target, while the safety stays the same.

Takeaway: The cost of each new target drops, while the safety stays the same.
"""
    slide = _new(prs, 17, "Built once; every new target is cheap", notes, ACT_MATTERS)
    add_bullets(slide, [
        "Fetch and vetting are shared by every target",
        "A new target: manifest, store, media",
        "A lab build is just another manifest",
        "One fix reaches every target that runs it",
        "Same evidence for every target",
    ], size=BULLET_PT)
    diagrams.fan_out(slide, V, future_dashed=True)


def slide_18(prs) -> None:
    notes = """
Put side by side, the difference is clear.

Getting software goes from doing it by hand to a pipeline that works from a reviewed list.
Dependencies go from something we could miss until the far side, to proven before the crossing.
Checks go from antivirus alone to signatures, malware, vulnerabilities and secrets.
For each target, we go from repeating everything to a manifest and a bundle.
And proof goes from someone's memory to a traced record for every file.

None of this needs Phase 2 or Phase 3. All of it is Phase 1, and all of it ran in the lab.
Phase 2 adds signing, and Phase 3 adds more automation. But I think Phase 1 alone is already a big step up.
It is a lot less work for us, and a lot easier to trust.

Takeaway: Phase 1 alone is a big step up.
"""
    slide = _new(prs, 18, "Worlds better than patching by hand", notes, ACT_MATTERS)
    add_table(
        slide,
        ["", "Today", "Phase 1"],
        [
            ["Get software", "By hand", "A pipeline, from a reviewed list"],
            ["Dependencies", "Easy to miss until the far side", "Proven before crossing"],
            ["Checks", "Antivirus", "Signatures, malware, vulnerabilities, secrets"],
            ["Per target", "Repeat everything", "A manifest and a bundle"],
            ["Proof", "Someone's memory", "A traced record for every file"],
        ],
        FULL_BOX,
        col_widths=[1.2, 2.2, 3.0],
        highlight_col=2,
    )
    # The table text is 14 pt by default; make it easier to read across a room.
    table = next(s for s in slide.shapes if s.name == "visual:table").table
    for row in table.rows:
        for cell in row.cells:
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(20)


def slide_19(prs) -> None:
    notes = """
This can look big. It isn't, when you break it down. There are eight steps.

Each step maps to one Phase 1 feature, and each one makes life better on its own.
The two blue steps are where I would start. Step 1 writes down what we run, in a reviewed list.
Step 2 fetches it automatically. Those two alone end the forgotten downloads.

Steps 3 to 5 add the one door, the checks inside and the approvals.
Steps 6 and 7 pack a bundle for each target and import it. Step 8 patches with the usual tools and proves where every file came from.

We do not start from zero. The lab code and docs are already in the repo.
So the first step is small, and every step after it is small too.

Takeaway: The work is a series of small, useful wins.
"""
    slide = _new(prs, 19, "Eight simple steps, and each one is a win on its own", notes,
                 ACT_MATTERS)
    add_bullets(slide, [
        "Each step maps to one Phase 1 feature",
        "Each one is useful by itself",
        "Start with steps 1 and 2",
        "The PoC code is our head start",
    ], box=BULLETS_BOX._replace(width=3.8), size=BULLET_PT)
    diagrams.staircase(slide, Box(4.6, V.top, V.left + V.width - 4.6, V.height), [
        ("Write down what we run", "P1-F1 Control plane",
         "One reviewed list, dependencies checked"),
        ("Fetch it automatically", "P1-F2 DMZ acquire",
         "No hand downloads or forgotten items"),
        ("Send it through one door", "P1-F3 Crossing 1, with P1-F0",
         "Only whole, sealed drops enter"),
        ("Check it again inside", "P1-F4 Vet",
         "Signatures, malware, known flaws, secrets"),
        ("Approve and promote", "P1-F5 Promote",
         "People decide risky items; rest flows"),
        ("Pack a bundle per target", "P1-F6 Bundle build",
         "Each target gets only what it runs"),
        ("Import and serve", "P1-F7 Import, with P1-F0",
         "All-or-nothing load, checked first"),
        ("Patch and prove it", "P1-F8 Pilots patched",
         "Patch with dnf or bootc; trace any file"),
    ], start_with=2)


def slide_20(prs) -> None:
    notes = """
We know it works, because we watched it work. We proved it end to end in the lab, on a real update.

The code, the docs and every screenshot are in the repo, so you can read them yourselves.
On this picture, the eight steps sit along the same path you saw on the first slide.

I would like us to start with steps 1 and 2. Step 1 is the catalog, a reviewed list of what we run, with its dependencies checked.
Step 2 fetches that list automatically, so the manual pulls end.
Both are small, and they pay off on their own. They also give us the base for every step after them.

I'm excited about this, and I hope you are too.
What questions do you have?

Takeaway: Leave excited, with a clear first step.
"""
    slide = _new(prs, 20, "The path is proven; let's build it for real", notes, ACT_MATTERS)
    add_bullets(slide, [
        "Proven end to end in the lab",
        "Code, docs and screenshots in the repo",
        "Start with steps 1 and 2: end manual pulls",
        "Questions",
    ], size=BULLET_PT)
    diagrams.whole_path(slide, V, steps=True)


SLIDES = [
    slide_01, slide_02, slide_03, slide_04, slide_05, slide_06, slide_07,
    slide_08, slide_09, slide_10, slide_11, slide_12, slide_13, slide_14,
    slide_15, slide_16, slide_17, slide_18, slide_19, slide_20,
]


def build_core(prs) -> None:
    """Add core slides 1 to 20."""
    for build in SLIDES:
        build(prs)
