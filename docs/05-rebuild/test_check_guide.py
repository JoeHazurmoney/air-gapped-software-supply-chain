"""Tests for check_guide.py. Run: python -m unittest docs/05-rebuild/test_check_guide.py -v"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_guide  # noqa: E402

REAL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SMALL_README = "### 1. One\n### 2. Two (VM)\n#### OpenShift sets: P1-F5-S2 (#147)\n"


class SlugTests(unittest.TestCase):
    def test_slug_examples(self):
        self.assertEqual(
            check_guide.github_slug("12. The drop: P1-F2-S5, one drop per kind from P1-F2-S8 (VM)"),
            "12-the-drop-p1-f2-s5-one-drop-per-kind-from-p1-f2-s8-vm",
        )
        self.assertEqual(
            check_guide.github_slug("Home-lab-only exception: Nexus telemetry proxy (#33)"),
            "home-lab-only-exception-nexus-telemetry-proxy-33",
        )
        self.assertEqual(check_guide.github_slug("The `drop` job"), "the-drop-job")

    def test_slug_uses_rendered_text(self):
        self.assertEqual(check_guide.github_slug("The [drop](x.md) job"), "the-drop-job")
        self.assertEqual(check_guide.github_slug("The *drop* and **run** jobs"), "the-drop-and-run-jobs")
        self.assertEqual(check_guide.github_slug("The _drop_ job"), "the-drop-job")
        self.assertEqual(check_guide.github_slug("The `lab_health` job"), "the-lab_health-job")

    def test_fence_closes_only_on_a_matching_bare_line(self):
        text = (
            "## One\n"
            "````md\n"
            "```\n"
            "# inner\n"
            "```bash\n"
            "````\n"
            "## Two\n"
        )
        self.assertEqual(check_guide.heading_slugs(text), {"one": 1, "two": 7})

    def test_info_string_line_does_not_close_a_fence(self):
        text = "## One\n```\n```bash\n# inner\n```\n## Two\n"
        self.assertEqual(check_guide.heading_slugs(text), {"one": 1, "two": 6})

    def test_tilde_fence(self):
        text = "## One\n~~~\n# inner\n```\n# more\n~~~\n## Two\n"
        self.assertEqual(check_guide.heading_slugs(text), {"one": 1, "two": 7})

    def test_indented_fence_in_a_list(self):
        text = "- item\n\n    ```bash\n    # inner\n    ```\n\n## Two\n"
        self.assertEqual(check_guide.heading_slugs(text), {"two": 7})

    def test_slugs_skip_fenced_headings(self):
        text = "## Real\n```bash\n# on host\n```\n"
        self.assertEqual(check_guide.heading_slugs(text), {"real": 1})

    def test_duplicate_heading_slugs(self):
        self.assertEqual(check_guide.heading_slugs("## A\n## A\n"), {"a": 1, "a-1": 2})

    def test_lab_steps_reads_numbered_headings(self):
        steps = check_guide.lab_steps(SMALL_README)
        self.assertEqual(set(steps), {1, 2})
        self.assertEqual(steps[1], ("1-one", 1))
        self.assertEqual(steps[2][0], "2-two-vm")

    def test_real_lab_readme_steps_are_contiguous(self):
        path = os.path.join(REAL_ROOT, "lab", "README.md")
        with open(path, encoding="utf-8") as fh:
            steps = check_guide.lab_steps(fh.read())
        top = max(steps)
        self.assertGreaterEqual(top, 29)
        self.assertEqual(set(steps), set(range(1, top + 1)))


class TempRepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.page = os.path.join(self.root, "docs", "05-rebuild", "page.md")
        self.write("lab/README.md", SMALL_README)

    def write(self, rel, text):
        full = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def check(self, text):
        return check_guide.check_anchors_and_steps(self.page, text, self.root)


class AnchorAndStepTests(TempRepoCase):
    def test_anchor_must_exist(self):
        self.write("docs/05-rebuild/other.md", "## Real\n")
        bad = self.check("See [x](other.md#nope).\n")
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0][0], 1)
        self.assertIn("anchor not found", bad[0][1])
        self.assertEqual(self.check("See [x](other.md#real).\n"), [])

    def test_missing_file_is_left_to_check_pages(self):
        self.assertEqual(self.check("See [x](gone.md#real).\n"), [])

    def test_own_page_anchor(self):
        self.assertEqual(self.check("## Here\n\n[x](#here)\n"), [])
        bad = self.check("## Here\n\n[x](#there)\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("anchor not found", bad[0][1])

    def test_urls_with_a_scheme_are_skipped(self):
        self.assertEqual(self.check("[x](https://example.com/a.md#nope)\n"), [])

    def test_step_text_must_match_anchor_number(self):
        bad = self.check("[step 1](../../lab/README.md#2-two-vm)\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("step 1", bad[0][1])
        self.assertEqual(self.check("[step 2](../../lab/README.md#2-two-vm)\n"), [])

    def test_step_range_numbers_must_exist(self):
        bad = self.check("[steps 1 to 9](../../lab/README.md#1-one)\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("9", bad[0][1])

    def test_issue_number_in_link_text_is_not_a_step(self):
        self.assertEqual(self.check("[step 2 (#147)](../../lab/README.md#2-two-vm)\n"), [])

    def test_story_id_in_link_text_is_not_a_step(self):
        self.assertEqual(self.check("[step 2 (P1-F5-S9)](../../lab/README.md#2-two-vm)\n"), [])

    def test_range_and_list_numbers_still_checked(self):
        for text in ("steps 1-9", "steps 1 and 9", "steps 1, 9", "steps 1 & 9"):
            bad = self.check("[%s](../../lab/README.md#1-one)\n" % text)
            self.assertEqual(len(bad), 1, text)
            self.assertIn("step 9", bad[0][1])
        self.assertEqual(self.check("[steps 1 and 2](../../lab/README.md#1-one)\n"), [])

    def test_bare_step_mention_fails(self):
        bad = self.check("Run step 2 next.\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("link", bad[0][1])

    def test_bare_mention_inside_link_or_code_is_fine(self):
        self.assertEqual(self.check("Run `step 2` first.\n"), [])
        self.assertEqual(self.check("Run [step 2](../../lab/README.md#2-two-vm).\n"), [])

    def test_bootc_airgap_line_exempt(self):
        self.assertEqual(self.check("Follow bootc-airgap's steps 1-3.\n"), [])

    def test_stage_word_not_flagged(self):
        self.assertEqual(self.check("Go back to stage 3.\n"), [])

    def test_links_in_code_fences_ignored(self):
        text = (
            "```\n"
            "[x](other.md#nope)\n"
            "[step 1](../../lab/README.md#2-two-vm)\n"
            "Run step 2 next.\n"
            "```\n"
        )
        self.assertEqual(self.check(text), [])


class CoverageTests(TempRepoCase):
    def test_coverage_reports_unlinked_steps(self):
        texts = {self.page: "[step 1](../../lab/README.md#1-one)\n"}
        msgs = check_guide.check_coverage(texts, self.root)
        self.assertEqual(len(msgs), 1)
        self.assertIn("lab/README.md:2:", msgs[0].replace("\\", "/"))
        self.assertIn("step 2", msgs[0])

    def test_coverage_clean_when_all_linked(self):
        texts = {
            self.page: "[step 1](../../lab/README.md#1-one)\n",
            os.path.join(self.root, "docs", "05-rebuild", "b.md"): "[step 2](../../lab/README.md#2-two-vm)\n",
        }
        self.assertEqual(check_guide.check_coverage(texts, self.root), [])


LONG_SENTENCE = " ".join(["word"] * 31) + ".\n"


class CheckTextTests(TempRepoCase):
    def run_check(self, text, page=None, **kw):
        return check_guide.check_text(page or self.page, text, self.root, **kw)

    def test_placeholder_home_allowed_real_home_flagged(self):
        self.assertEqual(self.run_check("Open C:\\Users\\<user>\\Documents now.\n"), [])
        self.assertEqual(self.run_check("Open C:/Users/<user>/x now.\n"), [])
        bad = self.run_check("Open C:\\Users\\alice\\Documents now.\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("vault path", bad[0])

    def test_placeholder_home_script_in_code_is_not_a_repo_path(self):
        text = "```\npowershell -File C:\\Users\\<user>\\repo\\x.ps1\n```\n"
        self.assertEqual(self.run_check(text), [])

    def test_code_paths_checked(self):
        self.write("lab/run-tools.sh", "")
        text = "```\nlab/run-tools.sh ansible-playbook lab/playbooks/missing.yml\n```\n"
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("lab/playbooks/missing.yml", bad[0])
        self.assertIn(":2:", bad[0])

    def test_code_paths_found_when_present(self):
        self.write("lab/run-tools.sh", "")
        self.write("lab/playbooks/real.yml", "")
        text = "```\nlab/run-tools.sh ansible-playbook lab/playbooks/real.yml\n```\n"
        self.assertEqual(self.run_check(text), [])

    def test_backslash_paths_in_code_checked(self):
        text = "```\npowershell -ExecutionPolicy Bypass -File lab\\hyperv\\Missing.ps1\n```\n"
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("Missing.ps1", bad[0])

    def test_line_continuation_backslash_is_not_part_of_the_path(self):
        self.write("lab/playbooks/real.yml", "")
        text = "```\nansible-playbook lab/playbooks/real.yml \\\n  -v\n```\n"
        self.assertEqual(self.run_check(text), [])
        text = "```\nansible-playbook lab/playbooks/real.yml\\\n```\n"
        self.assertEqual(self.run_check(text), [])

    def test_placeholder_tokens_skipped(self):
        text = (
            "```\n"
            "lab/<name>.yml\n"
            "$KEY\n"
            "~/supply-chain/lab/x.yml\n"
            "{{ var }}.yml\n"
            "lab/playbooks/*.yml\n"
            "```\n"
        )
        self.assertEqual(self.run_check(text), [])

    def test_absolute_paths_are_not_repo_paths(self):
        text = "```\nsudo /usr/local/bin/helper.sh\n```\n"
        self.assertEqual(self.run_check(text), [])
        # A drive path is already a leak, so it is reported once, not twice.
        bad = self.run_check("```\ncopy C:/tools/x.ps1\n```\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("vault path", bad[0])

    def test_ignored_runtime_paths_skipped(self):
        fenced = (
            "```\n"
            "lab/vendor/roles/x.yml\n"
            "../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519\n"
            ".e2e-vars.yml\n"
            "```\n"
        )
        self.assertEqual(self.run_check(fenced, sibling=self.root), [])
        prose = (
            "See `lab/vendor/roles/x.yml` here.\n"
            "See `../architecture-bootc-airgap/lab/.lab-secrets/id_ed25519` here.\n"
            "See `.e2e-vars.yml` here.\n"
        )
        self.assertEqual(self.run_check(prose, sibling=self.root), [])

    def test_urls_and_remote_targets_in_code_are_not_repo_files(self):
        text = (
            "```\n"
            "curl https://10.77.0.140/repository/raw-hosted/bundles/x/resolved.yaml\n"
            "scp lab/x.sh user@host:/tmp/x.sh\n"
            "```\n"
        )
        self.write("lab/x.sh", "")
        self.assertEqual(self.run_check(text), [])

    def test_leading_at_sign_is_not_part_of_the_path(self):
        text = "```\nansible-playbook -e @lab/vars.yml site.yml\n```\n"
        self.write("site.yml", "")
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("file not found: lab/vars.yml", bad[0])
        self.write("lab/vars.yml", "")
        self.assertEqual(self.run_check(text), [])

    def test_line_number_suffix_in_code_is_not_part_of_the_path(self):
        self.write("lab/playbooks/real.yml", "")
        self.assertEqual(self.run_check("```\nlab/playbooks/real.yml:12\nlab/playbooks/real.yml:12-20\n```\n"), [])
        bad = self.run_check("```\nlab/playbooks/gone.yml:12\n```\n")
        self.assertEqual(len(bad), 1)
        self.assertTrue(bad[0].endswith("file not found: lab/playbooks/gone.yml"))

    def test_leading_dot_slash_paths_are_checked(self):
        for token in (".\\lab\\hyperv\\Missing.ps1", "./lab/missing.sh", "lab/../lab/missing.sh"):
            bad = self.run_check("```\n%s\n```\n" % token)
            self.assertEqual(len(bad), 1, token)
            self.assertIn("issing", bad[0], token)
        self.write("lab/real.sh", "")
        self.assertEqual(self.run_check("```\n./lab/real.sh\n.\\lab\\real.sh\n```\n"), [])

    def test_dot_dot_path_that_leaves_the_repo_is_skipped(self):
        self.assertEqual(self.run_check("```\n../lab/missing.sh\n```\n"), [])

    def test_github_folder_in_code_is_checked(self):
        bad = self.run_check("```\n.github/workflows/gone.yml\n```\n")
        self.assertEqual(len(bad), 1)
        self.write(".github/workflows/here.yml", "")
        self.assertEqual(self.run_check("```\n.github/workflows/here.yml\n```\n"), [])

    def test_bare_name_must_exist(self):
        text = "Run `acquire.yml` now.\n"
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("acquire.yml", bad[0])
        self.write("lab/playbooks/acquire.yml", "")
        self.assertEqual(self.run_check(text), [])

    def test_bare_name_in_code_must_exist(self):
        text = "```\nansible-playbook acquire.yml\n```\n"
        self.assertEqual(len(self.run_check(text)), 1)
        self.write("lab/playbooks/acquire.yml", "")
        self.assertEqual(self.run_check(text), [])

    def test_name_index_can_be_passed_in(self):
        text = "Run `acquire.yml` now.\n"
        self.assertEqual(self.run_check(text, names={"acquire.yml"}), [])

    def test_snapshot_prose_path_checked(self):
        text = "See `snapshots/2026-12-04/lab/README.md` for it.\n"
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("snapshots/2026-12-04/lab/README.md", bad[0])
        self.write("snapshots/2026-12-04/lab/README.md", "")
        self.assertEqual(self.run_check(text), [])

    def test_sibling_checked_only_with_flag(self):
        text = "```\narchitecture-bootc-airgap/lab/missing.yml\n```\n"
        self.assertEqual(self.run_check(text), [])
        with tempfile.TemporaryDirectory() as sib:
            bad = self.run_check(text, sibling=sib)
            self.assertEqual(len(bad), 1)
            self.assertIn("missing.yml", bad[0])
            os.makedirs(os.path.join(sib, "lab"))
            with open(os.path.join(sib, "lab", "missing.yml"), "w") as fh:
                fh.write("")
            self.assertEqual(self.run_check(text, sibling=sib), [])

    def test_sibling_dotdot_prefix_and_prose(self):
        with tempfile.TemporaryDirectory() as sib:
            fenced = "```\n../architecture-bootc-airgap/lab/missing.yml\n```\n"
            self.assertEqual(len(self.run_check(fenced, sibling=sib)), 1)
            prose = "See `architecture-bootc-airgap/lab/missing.yml` for it.\n"
            self.assertEqual(len(self.run_check(prose, sibling=sib)), 1)
            self.assertEqual(self.run_check(prose), [])

    def test_stage_skeleton(self):
        stage = os.path.join(self.root, "docs", "05-rebuild", "01-x.md")
        bad = self.run_check("# T\n\n## What this stage builds\n", page=stage)
        self.assertTrue(any("missing heading: ## Steps" in m for m in bad))
        ordered = "\n".join(check_guide.STAGE_HEADINGS) + "\n"
        self.assertEqual(self.run_check(ordered, page=stage), [])
        swapped = list(check_guide.STAGE_HEADINGS)
        swapped[0], swapped[1] = swapped[1], swapped[0]
        bad = self.run_check("\n".join(swapped) + "\n", page=stage)
        self.assertEqual(len(bad), 1)
        self.assertIn("out of order", bad[0])
        readme = os.path.join(self.root, "docs", "05-rebuild", "README.md")
        self.assertEqual(self.run_check("# T\n", page=readme), [])

    def test_stage_skeleton_ignores_fenced_headings(self):
        stage = os.path.join(self.root, "docs", "05-rebuild", "01-x.md")
        text = "```\n" + "\n".join(check_guide.STAGE_HEADINGS) + "\n```\n"
        bad = self.run_check(text, page=stage)
        self.assertEqual(len([m for m in bad if "missing heading" in m]), 6)

    def test_skeleton_only_for_rebuild_pages(self):
        other = os.path.join(self.root, "docs", "03-as-built", "01-x.md")
        self.assertEqual(self.run_check("# T\n", page=other), [])

    def test_stage_headings_match_the_spec(self):
        self.assertEqual(
            check_guide.STAGE_HEADINGS,
            [
                "## What this stage builds",
                "## Before you start",
                "## Steps",
                "## What you should see",
                "## Compare with the lab as built",
                "## If it goes wrong",
            ],
        )

    def test_pending_marker(self):
        text = "Pending: " + check_guide.PENDING + "\n"
        bad = self.run_check(text)
        self.assertEqual(len(bad), 1)
        self.assertIn("snapshot section still pending", bad[0])
        self.assertEqual(self.run_check(text, allow_pending=True), [])

    def test_proof_files_skip_paths(self):
        proof = os.path.join(self.root, "docs", "05-rebuild", "proof", "cold-read.md")
        text = "[x](gone.md#nope)\nSee `lab/x.yml` and `lab/missing/` here.\n```\nlab/x.yml\n```\n"
        self.assertEqual(self.run_check(text, page=proof, paths=False), [])
        bad = self.run_check(text + LONG_SENTENCE, page=proof, paths=False)
        self.assertEqual(len(bad), 1)
        self.assertIn("sentence has 31 words", bad[0])

    def test_paths_off_skips_anchor_checks_too(self):
        self.write("docs/05-rebuild/other.md", "## Real\n")
        self.assertEqual(self.run_check("[x](other.md#nope)\n", paths=False), [])
        self.assertEqual(len(self.run_check("[x](other.md#nope)\n")), 1)

    def test_messages_sorted_by_line_and_carry_the_path(self):
        text = "[a](gone.md)\n" + LONG_SENTENCE + "```\nlab/x.yml\n```\n"
        bad = self.run_check(text)
        lines = [int(m[len(self.page) + 1:].split(":", 1)[0]) for m in bad]
        self.assertEqual(lines, sorted(lines))
        self.assertEqual(len(bad), 3)
        self.assertTrue(all(m.startswith(self.page + ":") for m in bad))

    def test_anchor_and_step_checks_run(self):
        bad = self.run_check("Run step 2 next.\n")
        self.assertEqual(len(bad), 1)
        self.assertIn("without a link", bad[0])

    def test_links_only(self):
        text = LONG_SENTENCE + "[x](gone.md)\nRun step 2 next.\n"
        bad = check_guide.check_links(self.page, text, self.root)
        self.assertEqual(len(bad), 1)
        self.assertIn("broken link", bad[0])
        self.write("docs/05-rebuild/other.md", "## Real\n")
        bad = check_guide.check_links(self.page, "[x](other.md#nope)\n", self.root)
        self.assertEqual(len(bad), 1)
        self.assertIn("anchor not found", bad[0])
        self.assertEqual(check_guide.check_links(self.page, "`lab/gone.yml`\n", self.root), [])


class MainTests(unittest.TestCase):
    def run_main(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_guide.main(argv)
        return code, out.getvalue()

    def temp_file(self, text, *parts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, *(parts or ("page.md",)))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return path

    def test_main_exit_codes(self):
        long_page = self.temp_file(LONG_SENTENCE)
        code, out = self.run_main([long_page])
        self.assertEqual(code, 1)
        self.assertIn("sentence has 31 words", out)
        clean_page = self.temp_file("A short line.\n")
        self.assertEqual(self.run_main([clean_page]), (0, ""))

    def test_main_proof_files_skip_path_checks(self):
        proof = self.temp_file("[x](gone.md)\nSee `lab/x.yml`.\n", "05-rebuild", "proof", "cold-read.md")
        self.assertEqual(self.run_main([proof]), (0, ""))

    def test_main_links_only(self):
        page = self.temp_file(LONG_SENTENCE + "[x](gone.md)\n")
        code, out = self.run_main(["--links-only", page])
        self.assertEqual(code, 1)
        self.assertIn("broken link", out)
        self.assertNotIn("sentence", out)
        clean = self.temp_file(LONG_SENTENCE)
        self.assertEqual(self.run_main(["--links-only", clean]), (0, ""))

    def test_main_pending_flag(self):
        page = self.temp_file(check_guide.PENDING + "\n")
        self.assertEqual(self.run_main([page])[0], 1)
        self.assertEqual(self.run_main(["--allow-pending", page]), (0, ""))

    def test_main_missing_file_is_a_problem(self):
        code, out = self.run_main(["no-such-page.md"])
        self.assertEqual(code, 1)
        self.assertIn("no-such-page.md", out)

    def make_repo(self, lab_links):
        """A temp repo with two lab steps and guide pages, one proof page. Returns its root."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        files = {
            "lab/README.md": SMALL_README,
            "docs/05-rebuild/a.md": lab_links.get("a", "A short line.\n"),
            "docs/05-rebuild/proof/cold-read.md": (
                "[x](gone.md)\nSee `lab/missing.yml`.\n" + lab_links.get("proof", "")
            ),
        }
        for rel, text in files.items():
            full = os.path.join(root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        return root

    def run_default(self, root, *flags):
        guide_dir = os.path.join(root, "docs", "05-rebuild")
        with mock.patch.object(check_guide, "_guide_dir", return_value=guide_dir):
            return self.run_main(list(flags))

    ALL_STEPS = "[step 1](../../lab/README.md#1-one)\n[step 2](../../lab/README.md#2-two-vm)\n"

    def test_main_default_run_is_clean_when_every_step_is_covered(self):
        root = self.make_repo({"a": self.ALL_STEPS})
        self.assertEqual(self.run_default(root), (0, ""))

    def test_main_default_run_reports_uncovered_steps(self):
        root = self.make_repo({"a": "[step 1](../../lab/README.md#1-one)\n"})
        code, out = self.run_default(root)
        self.assertEqual(code, 1)
        self.assertIn("step 2 is not linked", out)
        self.assertNotIn("step 1 is not linked", out)

    def test_main_default_run_coverage_ignores_proof_pages(self):
        root = self.make_repo({
            "a": "[step 1](../../lab/README.md#1-one)\n",
            "proof": "[step 2](../../../lab/README.md#2-two-vm)\n",
        })
        code, out = self.run_default(root)
        self.assertEqual(code, 1)
        self.assertIn("step 2 is not linked", out)

    def test_main_default_run_skips_paths_in_proof_pages(self):
        root = self.make_repo({"a": self.ALL_STEPS})
        code, out = self.run_default(root)
        self.assertNotIn("cold-read", out)

    def test_main_default_run_checks_guide_pages(self):
        root = self.make_repo({"a": self.ALL_STEPS + "[x](gone.md)\n"})
        code, out = self.run_default(root)
        self.assertEqual(code, 1)
        self.assertIn("broken link", out)

    def test_main_links_only_default_run_skips_proof_pages(self):
        root = self.make_repo({"a": "[x](gone.md)\n"})
        code, out = self.run_default(root, "--links-only")
        self.assertEqual(code, 1)
        self.assertIn("a.md", out)
        self.assertNotIn("cold-read", out)
        self.assertNotIn("not linked from any guide page", out)

    def test_main_links_only_skips_a_named_proof_page(self):
        root = self.make_repo({})
        proof = os.path.join(root, "docs", "05-rebuild", "proof", "cold-read.md")
        self.assertEqual(self.run_main(["--links-only", proof]), (0, ""))

    def test_main_sibling_flag(self):
        page = self.temp_file("```\narchitecture-bootc-airgap/lab/missing.yml\n```\n")
        self.assertEqual(self.run_main([page]), (0, ""))
        with tempfile.TemporaryDirectory() as sib:
            code, out = self.run_main(["--sibling", sib, page])
        self.assertEqual(code, 1)
        self.assertIn("missing.yml", out)


if __name__ == "__main__":
    unittest.main()
