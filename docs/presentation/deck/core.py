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

Between the phases are gates. A gate is a test we must pass before we move on.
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

GitLab released version 19.6.1 of its runner. The runner is the program that runs our build jobs.
Our catalog held 19.6.0. We will follow 19.6.1 from the vendor's website onto our servers.

There are eight stops, and you can see them here. On the next slides, a small bar at the top shows where we are.
At every stop, a person or a written rule decides before anything moves on.

Every screenshot you will see comes from our real lab. One honest note. We ran this bump on November 26.
The later stages were built November 28 to 30, so their screens are later runs. Slide 13's big picture is still from November 26.
I will say what each one shows when we get there.

Takeaway: A concrete example makes the whole path easy to follow.
"""
    slide = _new(prs, 7, "Follow one real update: gitlab-runner 19.6.0 to 19.6.1", notes,
                 ACT_FOLLOW)
    add_bullets(slide, [
        "A real vendor update, in the real lab",
        "Eight stops, from vendor to running server",
        "People decide at every merge",
        "Every screenshot is from the real lab",
    ], size=BULLET_PT)
    diagrams.journey(slide, V)


def slide_08(prs) -> None:
    notes = """
Stop 1 is the catalog. It starts with a reviewed change, not a download.

The catalog is a list in Git of everything we run. This is merge request 23, which is a proposed change that people review.
It moves the runner from 19.6.0 to 19.6.1. Look at the red and green lines.
The new size and the new digest were measured by a script, not typed by hand. A digest is a fingerprint of the file.

Then a pipeline runs checks. It found 16 active entries and no errors.
It also checked every dependency of the six package entries, 148 packages in all, and none were missing.
That is the missing-dependency problem, caught at the very start.
The merge button stays off until those checks are green.

Takeaway: What we run is a reviewed list in Git, and it's checked before anything is fetched.
"""
    slide = _new(prs, 8, "It starts with a reviewed change, not a download", notes,
                 ACT_FOLLOW, stop=1)
    add_bullets(slide, [
        "One merge request changes the version",
        "Values measured, not typed",
        "Checks find every dependency",
        "Can't merge until it's green",
    ], size=BULLET_PT)
    add_image(slide, _img("bump-mr-changes.png"), Box(V.left, V.top, V.width, 3.8),
              caption="Merge request !23: new size and digest, measured")
    add_callout(slide, "Pipeline check: 16 entries, 0 errors; 148 dependencies found",
                Box(V.left + 0.3, V.top + 3.95, V.width - 0.6, 0.7), color="target")


def slide_09(prs) -> None:
    notes = """
Stop 2 is the DMZ. Merging the change starts the acquire pipeline. That was pipeline 212.

Every job runs in a fresh container, so nothing is left over from an earlier run.
The jobs download version 19.6.1 and check the vendor's signature. Then each job seals a drop.
A drop is a folder of files plus a list of their hashes.

Look at the job graph. There is one job for each kind of content, such as packages, images, the catalog and vendor feeds.
Two jobs had nothing new to fetch, so they did nothing.
A ledger remembers what we already sent, so nothing is sent twice.

Nobody downloads by hand anymore. The same steps run the same way every time, and nothing gets forgotten.

Takeaway: No more hand downloads, and nothing forgotten.
"""
    slide = _new(prs, 9, "The DMZ fetches it the same way, every time", notes,
                 ACT_FOLLOW, stop=2)
    add_bullets(slide, [
        "The merge starts the pipeline",
        "Fresh container for every job",
        "Vendor signature checked",
        "Sealed drop with a hash list",
        "Only new content is sent",
    ], size=BULLET_PT)
    add_image(slide, _img("acquire-pipeline.png"), V,
              caption="Acquire pipeline #212: one job per kind of content")


def slide_10(prs) -> None:
    notes = """
Stop 3 is the first crossing. The DMZ pushes the drop through one door. At that door it can only add files.
It cannot read or change anything. The firewall allows that one flow and nothing else.

On top you can see the intake area in Nexus, our file store. Four sealed drops are waiting there.
Nothing inside trusts them yet.

Inside, an intake job runs every hour. It checks each file against the seal.
It also checks that no extra file is present, and that the drop came from the DMZ's sender.
If one file is wrong or missing, the whole drop is refused. The log below shows all four drops loaded.

After that they land in quarantine, which is a holding area. Nothing installs from quarantine.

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
    add_image(slide, _img("nexus-intake-raw.png"), Box(V.left, V.top, V.width, 1.95),
              caption="Four sealed drops wait in the intake area")
    add_image(slide, _img("intake-drop-log.png"), Box(V.left, V.top + 2.05, V.width, 2.7),
              caption="Intake log: all four drops loaded")


def slide_11(prs) -> None:
    notes = """
Stop 4 is vetting, and this is where we go well beyond antivirus. Vetting does not take the DMZ's word for anything.

It re-checks the vendor's signature, using the key pinned in our catalog. It scans for malware with ClamAV.
It checks that each file matches our reviewed catalog. It lists every part of the software in a bill of materials.
Then it scans that list for known vulnerabilities. It also scans images for secrets.

This is the verdict for the package drop. The key matched, the signature passed, and the verdict says passed.
The small strip is the reviewer page. The runner package has 277 components and no known vulnerabilities.

One honest detail. The first time, vetting would not say passed, because the drop had no copy of the vendor's key.
We fixed that the same evening and ran it again. Antivirus is one check of five.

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
    add_image(slide, _img("vetting-verdict-rpm-passed-inset.png"),
              Box(V.left, V.top, V.width, 2.95),
              caption="Verdict for the runner package drop: signature and verdict passed")
    add_image(slide, _img("reviewer-page-rpm-drop-inset.png"),
              Box(V.left, V.top + 3.1, V.width, 1.65),
              caption="Reviewer page: 277 components, 0 known vulnerabilities")


def slide_12(prs) -> None:
    notes = """
Stop 5 is promotion. I want to be honest here. We built promotion between November 28 and 30, after the bump.
So this screen is a later run of the same stage, on another drop. Pipeline 859 re-vetted a raw drop. It was not the runner.
I'm not claiming this screen carries 19.6.1.

Rules written down in Git decide what happens next. Most items pass the rules and promote on their own.
If a finding is Critical or High and a fix exists, a person has to approve it.
In this pipeline you can see the approve job waiting for a person.

Once an item is approved, it is copied into the approved store by its hash. Then we read it back and compare.
The store never overwrites, so approved content cannot be swapped later.
People spend their time only where judgment is needed. The rest flows.

Takeaway: People spend time only where judgment is needed.
"""
    slide = _new(prs, 12, "Rules handle the routine; people decide the risky items", notes,
                 ACT_FOLLOW, stop=5)
    add_bullets(slide, [
        "The rules are written down in Git",
        "Fixable Critical or High findings need a person",
        "Everything else promotes on its own",
        "The approved store never overwrites",
    ], size=BULLET_PT)
    add_image(slide, _img("pipeline-with-approval.png"), V,
              caption="Promotion pipeline: the approve job waits for a person")


def slide_13(prs) -> None:
    notes = """
Stop 6 is the target's lock. Like promotion, the bot was built after November 26.
The small picture below is merge request 15 from November 29. It is the bot's lock for target A, and it adds only the lock file. Pinned means fixed to one exact version.

After something is approved, a bot opens a merge request for each target that uses it.
A merge request is a proposed change that people review. The lock file lists every change the target would get.
The target's owner reads a short list and decides. Nothing ships until a person merges.

The big picture is from the original run on November 26, and it shows a safety net.
The catalog dropped 19.6.0, but target A still pinned it, so target A's checks went red.
That red was the system working. The owner learned right away, before any bundle was built. Then the owner moved the pins, and it went green.

Takeaway: Each target team stays in control of what reaches them.
"""
    slide = _new(prs, 13, "Each target's owner sees the change before it ships", notes,
                 ACT_FOLLOW, stop=6)
    add_bullets(slide, [
        "A bot opens a merge request per target",
        "A lock file lists every change",
        "Goes red if a pinned version is gone",
        "A person merges; nothing ships before",
    ], size=BULLET_PT)
    add_image(slide, _img("manifests-main-red-then-green-inset.png"),
              Box(V.left, V.top, V.width, 2.95),
              caption="Target A's main: #373 green, #369 red")
    add_image(slide, _img("first-lock-mr-inset.png"), Box(V.left, V.top + 3.05, V.width, 1.7),
              caption="MR !15: the bot's lock for target A")


def slide_14(prs) -> None:
    notes = """
Stop 7 builds the bundle. Like the last two stops, this was built after the bump.
This picture is bundle 2026.11-2. The 279-file numbers are from 2026.11-3.

The bundle is built from the merged lock file, and it holds only what that target's lock names.
This is the bundle's own summary page. It lists the commits it was built from, the tool versions and its proofs.
The page lists six proofs, and all of them pass. Five show here, because the picture cuts off the sixth.

Before the bundle leaves, the build proves the target can install every package with nothing else.
That is the missing-dependency problem again, caught before the crossing, not after.
Then the bundle is written to media and checked with a hash. A custody log records every move.
The bundle we imported, 2026.11-3, holds 279 files and 7.6 GB.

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
    add_image(slide, _img("bundle-summary.png"), Box(V.left, V.top, V.width, 3.9),
              caption="The bundle's own summary page: sources, tools and proofs")
    add_callout(slide, "Six proofs, all pass",
                Box(V.left + 0.3, V.top + 4.05, V.width - 0.6, 0.65), color="target")


def slide_15(prs) -> None:
    notes = """
Stop 8 is the target. The import runs on the target's side. Like the stops before it, this was built after the bump, so these are later runs.

The import checks all 279 files first. Then it loads them, checks that every dependency is there, and commits.
It is all or nothing. You can see it in the terminal. One note: the curl error line is real.
It was one readiness try while a web server restarted, and the next try passed.

Then servers patch the normal way. A package host uses dnf upgrade. An image host uses bootc upgrade, and it can roll back.
Our runner update installed 68 packages, all from the local store. The card shows the end of that install.
The import above is bundle 2026.11-3. The install is from 2026.11-4, a later bundle that added the tar package.
The pilot has no internet link, and dnf could see only our four local repos.

Takeaway: Nothing new for the target's admins to learn.
"""
    slide = _new(prs, 15, "Patched with the tools we already use", notes, ACT_FOLLOW, stop=8)
    add_bullets(slide, [
        "Import checks all 279 files first",
        "All or nothing, then served locally",
        "dnf upgrade patches a package host",
        "bootc upgrade updates an image host, with rollback",
        "Runner 19.6.1 installs, 68 packages, all local",
    ], size=BULLET_PT)
    add_image(slide, _img("import-terminal-inset.png"), Box(V.left, V.top, V.width, 2.2),
              caption="Import on tgta-import01: checked, loaded, committed")
    add_terminal(slide, [
        "===== 13:59:11 3 dnf install gitlab-runner-19.6.1-1",
        "tgta-pilot01 | CHANGED | rc=0 >>",
        "Transaction Summary",
        "Install  68 Packages",
        "Total download size: 575 M",
        "Complete!",
    ], Box(V.left, V.top + 2.35, V.width, 2.0),
        title="tgta-pilot01, bundle target-a-2026.11-4")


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

I would like us to start with step 1, the catalog. It is a reviewed list of what we run, with its dependencies checked.
It is small, and it pays off on its own. It also gives us the base for every step after it.

I'm excited about this, and I hope you are too.
What questions do you have?

Takeaway: Leave excited, with a clear first step.
"""
    slide = _new(prs, 20, "The path is proven; let's build it for real", notes, ACT_MATTERS)
    add_bullets(slide, [
        "Proven end to end in the lab",
        "Code, docs and screenshots in the repo",
        "Start with step 1: the catalog",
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
