# PC-F1-S4 Show-and-tell deck Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Joe's Phase 1 show-and-tell deck as a PowerPoint file: 20 core slides and 30 backup slides, each with speaker notes, real lab screenshots and native diagrams.

**Architecture:** A Python script builds the `.pptx` with `python-pptx`, inside a pinned Python container. Slide content is data in two modules (core and backup). Small primitives and diagram functions draw every slide. Tests open the built file and check the slide rules. PowerPoint on Windows renders the PNG previews and the PDF, through a PowerShell script.

**Tech Stack:** Python 3.14 (`python:<exact 3.14.x>-slim`, pinned by digest), python-pptx 1.0.2, Pillow, pytest, Docker Desktop (run from Git Bash with `MSYS_NO_PATHCONV=1`), PowerShell 5.1 with PowerPoint 16 COM for rendering.

**Spec:** `docs/superpowers/specs/2026-11-30-pc-f1-s4-show-and-tell-design.md` (approved by Joe, 2026-11-30). The spec holds every headline, bullet, visual and voice track. Copy them from it; don't re-invent them.

## Global Constraints

- 20 core slides, then a divider slide titled `Backup`, then 30 backup slides (B1 to B30), in the spec's order.
- One idea per slide. A takeaway headline of at most 12 words. At most 5 bullets, each at most 9 words. No paragraphs on a slide.
- Every slide has a supporting visual: a screenshot, a native diagram, a terminal card or a table.
- Every slide has speaker notes. The notes are the voice track in Joe's first person. The last line starts with `Takeaway:`.
  - Core notes: 100 to 180 words each, and at most 3,300 words in total (about 25 minutes at 130 words a minute).
  - Backup notes: 40 to 120 words each.
- Writing: about an 8th-grade reading level, and every sentence in the notes is 30 words or fewer. Plain words. Expand or avoid jargon for a 1-year engineer.
- Never use the words "government" or "military" anywhere, notes included. Say "users", "teams" or "targets".
- Today's risks are hypothetical: what *could* go wrong. Never say a manual pull actually caused harm. Name only checks that were built.
- Every number on a slide comes from the spec, a screenshot caption in the vault's `screenshots/Screenshots.md`, or a record file. Don't invent numbers.
- No secrets: no tokens, passwords or keys in any text or image. The vault screenshots were already checked; crops don't change that.
- A clean new theme. Don't use `Architectural Overview.pptx` (Joe, 2026-11-30).
- Slide size 16:9, 13.333 × 7.5 inches. Fonts: `Segoe UI` and `Segoe UI Semibold` for text, `Consolas` for terminal cards. These are on every Windows PC.
- Zone colors, used the same way on every diagram: DMZ amber `#C77700`, vetting blue `#1F5FBF`, target green `#1B7F4C`, firewall and refusals red `#C62828`. Headline ink navy `#0B1F3A`, body ink `#1F2937`, muted `#6B7280`, rules `#E5E7EB`, background white `#FFFFFF`, light panel `#F3F6FA`.
- Project code runs in the Python container, never on the host's Python. Only `render.ps1` runs on Windows, because it drives PowerPoint.
- The build output is `docs/presentation/supply-chain-phase-1.pptx` and `docs/presentation/supply-chain-phase-1.pdf`, both committed. Previews go to `docs/presentation/out/`, which git ignores.

## Review Focus

1. **Text that overflows its box in PowerPoint.** python-pptx doesn't measure text. Expect every box to hold its text at the set size. Task 6 looks at every rendered slide and fixes overflow by shortening or resizing, never by shrinking text below 14 pt (body) or 12 pt (captions and terminal cards).
2. **Screenshots too small to read on a projector.** Expect the part that matters to be readable. Crop each screenshot to that part. Test: every picture shows at least 90 source pixels per displayed inch (Task 2).
3. **Low contrast.** Expect text to stay readable on a dim projector. Test: every text color on its fill has a contrast ratio of at least 4.5 (Task 1).
4. **A secret in a terminal card.** Terminal cards copy lines from the vault's `.txt` records. Test: no text in the deck matches `glpat-`, `password`, `token=`, `BEGIN .*PRIVATE KEY` or `secret:` (Task 4).
5. **PowerPoint asks to repair the file.** Expect it to open cleanly. Task 6 opens it through PowerPoint COM, and `render.ps1` fails if PowerPoint reports an error.

---

## File structure

All new, under `docs/presentation/`:

| File | Responsibility |
|---|---|
| `Dockerfile` | The build image: pinned Python slim by digest, plus `requirements.txt` |
| `requirements.txt` | Exact versions: python-pptx, Pillow, pytest |
| `make.sh` | Git Bash entry: `images`, `build`, `test`, `all`. Runs each in the container |
| `render.ps1` | Windows only: opens the pptx in PowerPoint, exports `out/preview/slide-NN.png` and the PDF |
| `README.md` | How to rebuild, render and change the deck |
| `crops.json` | Each image used: its vault source, output name and crop box |
| `prepare_images.py` | Crops the vault screenshots into `img/` from `crops.json` |
| `img/` | The cropped PNGs, committed |
| `build_deck.py` | `main(out: Path) -> None`: builds core, divider, backup; saves |
| `deck/__init__.py` | empty |
| `deck/theme.py` | Sizes, colors, fonts, layout boxes |
| `deck/primitives.py` | Slide skeleton, bullets, image, terminal card, table, callout, journey bar |
| `deck/diagrams.py` | Native shape diagrams |
| `deck/core.py` | Content of core slides 1 to 20 |
| `deck/backup.py` | The divider and backup slides B1 to B30 |
| `tests/conftest.py` | Builds the deck once per session into a temp file |
| `tests/test_primitives.py`, `tests/test_diagrams.py`, `tests/test_images.py`, `tests/test_deck.py` | The tests |
| `.gitignore` | `out/` |

---

### Task 1: Container, theme and slide primitives

**Files:**
- Create: `docs/presentation/Dockerfile`, `requirements.txt`, `make.sh`, `.gitignore`, `deck/__init__.py`, `deck/theme.py`, `deck/primitives.py`, `build_deck.py`, `tests/conftest.py`, `tests/test_primitives.py`

**Interfaces:**
- Produces (`deck/theme.py`):
  - `SLIDE_W_IN = 13.333`, `SLIDE_H_IN = 7.5`
  - `COLORS: dict[str, str]` with keys `navy, ink, muted, rule, bg, panel, dmz, vet, target, danger, ok`, hex without `#` (values from Global Constraints; `ok` is `#1B7F4C`).
  - `FONT = "Segoe UI"`, `FONT_SEMIBOLD = "Segoe UI Semibold"`, `MONO = "Consolas"`
  - `Box = NamedTuple("Box", [("left", float), ("top", float), ("width", float), ("height", float)])`, in inches.
  - Layout boxes: `HEADLINE_BOX`, `BULLETS_BOX` (left 40% of the content area), `VISUAL_BOX` (right 60%), `FULL_BOX` (whole content area under the headline), `JOURNEY_BOX` (a thin strip above the headline).
  - `contrast_ratio(fg_hex: str, bg_hex: str) -> float` (WCAG formula).
- Produces (`deck/primitives.py`). Every function names the shapes it adds, because the tests find them by name:
  - `new_presentation() -> Presentation`: 16:9, blank layout available.
  - `add_slide(prs, *, headline: str, notes: str, act: str | None = None, number: str | None = None) -> Slide`: white background; a small act label top-left (`act`); the headline (`headline`, 30 pt semibold navy); a thin accent rule under it; the slide number bottom-right (`number`); notes set. Shape names: `act`, `headline`, `number`.
  - `add_bullets(slide, bullets: list[str], box: Box = BULLETS_BOX, size: int = 22) -> None`: one paragraph per bullet with a colored square marker, named `bullets`. Raises `ValueError` for more than 5 bullets or a bullet over 9 words.
  - `add_image(slide, path: Path, box: Box, caption: str | None = None) -> None`: fits inside `box`, keeping its aspect, centred; a 1 pt `rule` border; named `visual:image`; an optional caption below (12 pt muted, named `caption`).
  - `add_terminal(slide, lines: list[str], box: Box, title: str | None = None) -> None`: dark rounded panel (`#111827`), `Consolas` 14 pt light text (`#E5E7EB`), green for lines starting `OK`, `PASS` or `TRACE OK`. A group named `visual:terminal`.
  - `add_table(slide, header: list[str], rows: list[list[str]], box: Box, col_widths: list[float] | None = None, highlight_col: int | None = None) -> None`: header row navy with white text, banded rows; `highlight_col` gets the `vet` color text. Named `visual:table`.
  - `add_callout(slide, text: str, box: Box, color: str = "danger") -> None`: rounded label with a colored outline, 14 pt, named `callout`.
  - `add_journey_bar(slide, current: int | None) -> None`: eight small numbered steps in `JOURNEY_BOX` (catalog, acquire, intake, vetting, promote, target lock, bundle, patch). `current` (1 to 8) is filled navy, the rest outlined. A group named `journey`.
- Produces (`build_deck.py`): `main(out: Path) -> None`. In this task it builds a two-slide smoke deck (one bullets + image slide, one terminal slide), so the pipeline runs end to end. Task 4 replaces the body.
- Produces (`tests/conftest.py`): a session fixture `deck_path` that calls `build_deck.main()` into `tmp_path_factory` and returns the path; a fixture `prs` that opens it.

- [ ] **Step 1: Pin the image.** Find the newest Python 3.14.x slim tag on Docker Hub and its digest (`docker pull python:3.14.<x>-slim`, then `docker inspect --format '{{index .RepoDigests 0}}'`). `FROM python:3.14.<x>-slim@sha256:<digest>`. `requirements.txt`: `python-pptx==1.0.2`, and the newest Pillow and pytest releases, exact. Run as a non-root user. Workdir `/work`.
- [ ] **Step 2: Write `make.sh`.** `set -euo pipefail`. Builds the image as `asc-deck:local` if missing (or with `--rebuild`). Runs with `MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W)":/work -w /work/docs/presentation asc-deck:local …` from the repo root. The `images` target also mounts the vault read-only at `/vault` (default `$HOME/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots`, override with `VAULT_SHOTS`). Targets: `images` → `python prepare_images.py`, `build` → `python build_deck.py`, `test` → `python -m pytest -q tests`, `all` → build then test.
- [ ] **Step 3: Write the failing tests** in `tests/test_primitives.py`:
  - `test_add_bullets_rejects_six`: six bullets raise `ValueError`.
  - `test_add_bullets_rejects_long_bullet`: a 10-word bullet raises `ValueError`.
  - `test_slide_has_named_parts`: after `add_slide(..., act="Act 1", number="3")`, the slide has shapes named `act`, `headline` and `number`, and the notes text equals the `notes` argument.
  - `test_image_fits_box`: `add_image` with a 1440×960 test image (made with Pillow in `tmp_path`) into `Box(1, 2, 6, 3)` stays inside the box, and its aspect ratio is kept within 1%.
  - `test_journey_bar_marks_current`: `add_journey_bar(slide, 3)` makes a group named `journey` with 8 step shapes; only step 3 is filled navy.
  - `test_text_contrast`: `contrast_ratio` ≥ 4.5 for `ink` on `bg`, `navy` on `bg`, `muted` on `bg`, `#E5E7EB` on `#111827`, white on `navy`, and `vet` on `panel`.
- [ ] **Step 4: Run them, expect failures:** `bash docs/presentation/make.sh test` → import errors.
- [ ] **Step 5: Implement** `theme.py`, `primitives.py`, the smoke `build_deck.py` and `conftest.py`. Use a muted color that passes 4.5:1; darken it if `#6B7280` doesn't.
- [ ] **Step 6: Run `bash docs/presentation/make.sh all`.** Expected: the build writes the pptx, and all tests pass.
- [ ] **Step 7: Commit:** `feat(deck): build container, theme and slide primitives (#189)`.

### Task 2: Screenshot crops

**Files:**
- Create: `docs/presentation/crops.json`, `prepare_images.py`, `img/*.png`, `tests/test_images.py`

**Interfaces:**
- Produces (`crops.json`): a list of `{"out": "<name>.png", "src": "<folder>/<file>.png", "box": [left, top, right, bottom] | null, "note": "<what the crop keeps>"}`. `src` is relative to the vault's `screenshots/` folder. `box` is in source pixels; `null` keeps the whole image.
- Produces (`prepare_images.py`): `prepare(vault: Path, out_dir: Path, crops: list[dict]) -> list[Path]`. It crops, saves optimised PNGs, and fails if a source is missing.
- Produces: the image names Tasks 4 and 5 use. Name each `out` after its source file, minus the number prefix (for example `bump-mr-changes.png`).

- [ ] **Step 1: List every image** the spec's core and backup slides name. Open each source in the vault (`C:/Users/user/OneDrive/Documents/obsidian/architecture-software-supply-chain/screenshots/`) and look at it. Pick a crop box that keeps the part the slide is about and drops the browser chrome and empty space. Write `crops.json`. Two-image slides get two entries.
- [ ] **Step 2: Write the failing tests** in `tests/test_images.py`:
  - `test_every_crop_has_an_image`: each `out` in `crops.json` exists in `img/`.
  - `test_no_unused_images`: every PNG in `img/` is listed in `crops.json`.
  - `test_images_are_sharp_enough`: each image is at least 900 px wide or 500 px tall, so it shows at least 90 px per inch at the size it's placed (the deck test in Task 4 checks the placed size).
  - `test_img_folder_size`: `img/` totals under 15 MB.
- [ ] **Step 3: Run** `bash docs/presentation/make.sh test`: the image tests fail.
- [ ] **Step 4: Implement `prepare_images.py`** with Pillow. Save with `optimize=True`. Run `bash docs/presentation/make.sh images`.
- [ ] **Step 5: Look at every output image.** Each must show what its slide needs, readably, and no secret. Adjust boxes and re-run until they do.
- [ ] **Step 6: Run the tests:** all pass.
- [ ] **Step 7: Commit:** `feat(deck): crop the lab screenshots for the deck (#189)`.

### Task 3: Native diagrams

**Files:**
- Create: `docs/presentation/deck/diagrams.py`, `tests/test_diagrams.py`

**Interfaces:**
- Consumes: `theme.Box`, `theme.COLORS`, the fonts.
- Produces: each function draws into `box` as one group named `visual:<function name>` and returns `None`. All text 14 pt or larger. All shapes stay inside `box`.
  - `whole_path(slide, box, steps: bool = False)`: vendors → DMZ → vetting enclave → targets, left to right, in zone colors, with the two crossings labelled. With `steps=True`, small numbered markers 1 to 8 sit along the path (slide 20).
  - `manual_today(slide, box)`: the internet, a person, a USB drive, then six targets, each reached by its own hand-carried arrow (slide 2).
  - `fan_out(slide, box, future_dashed: bool)`: one pipeline → an approved store → Target A plus Targets B to F and three lab builds. With `future_dashed=True`, Target A is solid and labelled "proven"; the rest are dashed and labelled "next" (slide 17). With `False`, all solid (slide 3).
  - `phases(slide, box, here: int = 1)`: Phase 1 → Gate 1 → Phase 2 → Gate 2 → Phase 3, with a "We are here" marker on phase `here` (slide 4).
  - `zones(slide, box)`: three zones, the firewall between DMZ and vetting, the one-way media between vetting and target (slide 5).
  - `gates(slide, box)`: five gates in a row, each with a check mark and one word: signature, seal, re-check, read-back, import (slide 6).
  - `journey(slide, box)`: the eight stops of the worked example, large and numbered (slide 7).
  - `staircase(slide, box, steps: list[tuple[str, str, str]])`: eight rising steps; each tuple is (plain name, feature ID, win) (slide 19, B27).
  - `trace_chain(slide, box, links: list[str])`: an installed file on the left, the vendor on the right, one box per link between (slide 16, B24).
  - `roles(slide, box)`: three people, each with what they decide: catalog owner, approver, target owner (B2).
  - `cadence(slide, box)`: a week timeline: fetch and vet weekly, release when the team is ready (B26).
- [ ] **Step 1: Write the failing tests** in `tests/test_diagrams.py`, one parametrised test over every function with sample arguments:
  - `test_diagram_is_one_named_group`: the slide gains exactly one group, named `visual:<name>`.
  - `test_diagram_stays_in_box`: every child shape's extents sit inside `box` (allow 0.01 in).
  - `test_diagram_text_size`: every run with a set size is 14 pt or larger.
  - `test_fan_out_dashes_the_future`: with `future_dashed=True`, exactly one target shape has a solid outline and the other targets and lab builds are dashed.
  - `test_zone_colors`: `zones` uses the `dmz`, `vet` and `target` colors.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement** with autoshapes and connectors. Keep each diagram simple: few words, big shapes, clear arrows.
- [ ] **Step 4: Run the tests:** all pass.
- [ ] **Step 5: Commit:** `feat(deck): native diagrams for the deck (#189)`.

### Task 4: Core slides 1 to 20

**Files:**
- Create: `docs/presentation/deck/core.py`, `tests/test_deck.py`
- Modify: `docs/presentation/build_deck.py` (replace the smoke body)

**Interfaces:**
- Consumes: primitives (Task 1), image names (Task 2), diagrams (Task 3).
- Produces: `build_core(prs) -> None`, adding slides 1 to 20. `build_deck.main()` calls `build_core`, then `backup.build_backup` if that module exists (Task 5 adds it).
- [ ] **Step 1: Write the failing tests** in `tests/test_deck.py`. They read the built deck through the `prs` fixture. Until Task 5, the divider and backup tests are skipped when there's no `Backup` slide.
  - `test_core_count`: the slides before the one headlined `Backup` number exactly 20. Before Task 5, the whole deck is 20.
  - `test_headline_length`: each headline is 12 words or fewer.
  - `test_bullets_rules`: each `bullets` shape has at most 5 paragraphs, each 9 words or fewer.
  - `test_every_slide_has_a_visual`: each slide has a shape or group whose name starts with `visual:`.
  - `test_notes_end_with_takeaway`: the last non-empty notes line starts with `Takeaway:`.
  - `test_core_notes_length`: each core slide's notes are 100 to 180 words; the core total is 3,300 or fewer.
  - `test_notes_sentence_length`: no sentence in any notes is over 30 words. Split on `.`, `?` and `!` followed by a space or the end.
  - `test_banned_words`: no slide text or notes contain `government` or `military`, ignoring case.
  - `test_no_secret_patterns`: no text matches `glpat-`, `password`, `token=`, `BEGIN .*PRIVATE KEY` or `secret:`, ignoring case.
  - `test_shapes_inside_slide`: every shape sits inside 13.333 × 7.5 in.
  - `test_pictures_sharp`: every picture shows at least 90 source pixels per displayed inch, by width.
  - `test_journey_bar_on_stops`: slides 8 to 15 carry a `journey` group, with stop 1 to 8 current in order. Slide 16 and others don't carry it.
  - `test_act_labels`: slides 1 to 4 say `Why`, 5 to 6 `How it works`, 7 to 16 `Follow one update`, 17 to 20 `Why it matters`. Slide 1 (the title) may omit the label.
- [ ] **Step 2: Run** `bash docs/presentation/make.sh test`: they fail.
- [ ] **Step 3: Write `core.py`.** For each slide, take the headline, bullets, visual and voice track from the spec's "Core slides". Then write the full notes from the voice track:
  - Joe speaking, first person, 100 to 180 words, ending `Takeaway: <the spec's takeaway>`.
  - Add one concrete detail from the screenshot caption where it helps, such as "MR !23", "four drops loaded" or "68 packages".
  - Slides 12 to 15 use runs after the 2026-11-26 bump. Say plainly in the notes that those stages were built later, and these screens are later runs carrying the same 19.6.1 runner.
  - Slide 1 is a title slide: large title, subtitle and the `whole_path` diagram. It has no bullets.
  - Slide 18's table replaces bullets: use `add_table` with the spec's five rows, `Today` and `Phase 1` columns, and `highlight_col=2`.
  - Terminal cards copy lines verbatim from the vault `.txt` files the spec names. Keep 6 to 10 lines. Trim long hashes to 12 characters plus `…`.
- [ ] **Step 4: Run** `bash docs/presentation/make.sh all`: all tests pass.
- [ ] **Step 5: Commit:** `feat(deck): core slides 1-20 with speaker notes (#189)`.

### Task 5: The divider and backup slides B1 to B30

**Files:**
- Create: `docs/presentation/deck/backup.py`
- Modify: `docs/presentation/tests/test_deck.py` (un-skip the backup tests)

**Interfaces:**
- Consumes: as Task 4.
- Produces: `build_backup(prs) -> None`. It adds a divider slide headlined `Backup`, with the subtitle "Detail for questions", then B1 to B30 in the spec's order. Each backup slide's act label is `Backup · supports slide <n>` (B29 and B30 say `Backup`). Its slide number shows `B<n>`.
- [ ] **Step 1: Add the failing tests:**
  - `test_backup_count`: exactly 30 slides after the divider.
  - `test_backup_notes_length`: each backup slide's notes are 40 to 120 words.
  - `test_backup_numbers`: the `number` shapes read `B1` to `B30` in order.
  - The divider is exempt from the bullets and visual rules, but its notes still end with `Takeaway:`.
- [ ] **Step 2: Run the tests:** they fail.
- [ ] **Step 3: Write `backup.py`** from the spec's "Backup slides" table. Each slide gets a headline (the spec's), up to 5 bullets that explain the visual, the visual, and notes. Use these sources for the detail:
  - The screenshot captions in the vault's `screenshots/Screenshots.md`.
  - `C:/Users/user/AppData/Local/Temp/claude/c--Users-user-Documents-claude-code-architecture-software-supply-chain/3fe1693a-eada-4e76-bbf3-420194264701/scratchpad/deck-facts.md`.
  - The vault's `plan/phased-plan.md` for B3 to B6 and B26.
  - B27's staircase uses the spec's "The eight steps" table.
- [ ] **Step 4: Run** `bash docs/presentation/make.sh all`: all tests pass.
- [ ] **Step 5: Commit:** `feat(deck): backup slides B1-B30 (#189)`.

### Task 6: Render, visual pass, README and the record

**Files:**
- Create: `docs/presentation/render.ps1`, `docs/presentation/README.md`, `docs/presentation/supply-chain-phase-1.pdf`
- Modify: any deck module the visual pass needs

**Interfaces:**
- Produces (`render.ps1`): parameters `-Pptx` (default `supply-chain-phase-1.pptx`) and `-OutDir` (default `out/preview`). It opens the file read-only and windowless through `PowerPoint.Application`. It exports each slide as `slide-NN.png` at 1600 px wide and saves the PDF beside the pptx. It quits PowerPoint in a `finally` block, and exits non-zero on any error. Run it with `powershell -ExecutionPolicy Bypass -File`.
- [ ] **Step 1: Write `render.ps1`** and run it on the built deck.
- [ ] **Step 2: Look at every preview PNG.** Check for text overflowing or clipped, overlaps, a diagram too busy to read at a glance, a screenshot too small to read, odd alignment, and inconsistent spacing between slides. Fix each in the deck modules, rebuild, re-render and look again. Repeat until every slide is clean. Note what changed.
- [ ] **Step 3: Write `README.md`:** what the deck is, how to rebuild (`make.sh images`, `make.sh all`, then `render.ps1`), where the content lives, the rules the tests enforce, and that the images come from the vault.
- [ ] **Step 4: Run** `bash docs/presentation/make.sh all`, then `render.ps1`. Both are clean.
- [ ] **Step 5: Commit:** `feat(deck): render previews and the PDF, README (#189)`.
- [ ] **Step 6 (controller):** copy three preview PNGs (slides 1, 16 and 19) into the vault's `screenshots/PC-F1-S4/`, with captions in `Screenshots.md`. Run `python docs/superpowers/sync_to_vault.py`. Update the vault's PC-F1 note, the Kanban card and the implementation notes. Then the final review, the PR (`Closes #189`) and its link.
