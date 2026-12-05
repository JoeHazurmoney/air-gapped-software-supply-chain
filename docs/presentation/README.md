# PC-F1-S4 show-and-tell deck

This folder builds the show-and-tell deck for Phase 1. It tells one story: how a new GitLab EE version (19.6.2) travels from the vendor to a patched server.

The deck has 58 slides:

- Slides 1 to 20 are the core talk.
- Slide 21 is a divider.
- Slides 22 to 58 are the backup slides, B1 to B37. Each one backs up a core slide with proof.

Two files come out of the build, and both are kept in Git:

- `supply-chain-phase-1.pptx` is the deck.
- `supply-chain-phase-1.pdf` is the same deck, saved by PowerPoint.

## Rebuild the deck

Run these from Git Bash, in the repo root. The code runs in a Docker container, not on your own Python.

```bash
bash docs/presentation/make.sh images   # crop the screenshots (only when crops.json changes)
bash docs/presentation/make.sh all      # build the pptx, then run the tests
```

The first run builds the container image. Use `make.sh --rebuild` if you change `requirements.txt`.

Then render the previews and the PDF. This needs Windows and PowerPoint:

```powershell
powershell -ExecutionPolicy Bypass -File docs/presentation/render.ps1
```

`render.ps1` opens the deck read-only and saves one PNG per slide in `out/preview/`. It also saves the PDF next to the pptx. If PowerPoint is already open with your own decks, the script leaves it running and closes only the deck it opened. Look at the PNGs before you commit. The `out/` folder is not tracked.

## Where the content lives

| File | What it holds |
| --- | --- |
| `deck/core.py` | The 20 core slides: headlines, bullets, speaker notes, layout. |
| `deck/backup.py` | The divider and the 37 backup slides. |
| `deck/diagrams.py` | Every diagram, drawn from native PowerPoint shapes. |
| `deck/primitives.py` | Shared pieces: bullets, images, terminal cards. |
| `deck/theme.py` | Colors, fonts, sizes and slide geometry. |
| `crops.json` | The list of screenshot crops, each with a note that says why. |
| `prepare_images.py` | Reads `crops.json` and writes the cropped PNGs to `img/`. |
| `build_deck.py` | Puts it all together and writes the pptx. |

## Speaker notes

Each slide's notes carry the voice track. They are what the presenter says, written in plain sentences, and they end with a one-line takeaway. Edit the notes in `core.py` and `backup.py`, not in PowerPoint. A rebuild replaces the whole file.

## Screenshots

The images come from the vault's `screenshots/` folder, which sits outside the repo. `make.sh images` mounts that folder read-only at `/vault` in the container. Set `VAULT_SHOTS` if your vault is somewhere else.

Each entry in `crops.json` names its source file, the crop box in source pixels and a note. An entry may also list a `blank` rectangle. That area is painted white before the crop, to hide a GitLab pop-up that floated over the text. The note says when this is used.

The cropped images are kept in `img/`, so a rebuild does not need the vault.

## Rules the tests enforce

`make.sh all` runs the tests after the build. They fail if a rule breaks.

- There are exactly 20 core slides, then a divider, then 37 backup slides.
- A headline has 12 words or fewer. A slide has 5 bullets or fewer, and each bullet has 9 words or fewer.
- Body text is at least 14 pt. Captions and terminal text are at least 12 pt.
- Every core slide has a visual: an image, a diagram or a terminal card.
- Core notes run 100 to 180 words, and 3,300 words in total. Backup notes run 40 to 120 words. Every note ends with a takeaway.
- No sentence in the notes has more than 30 words.
- A short list of banned words never appears in any slide or note.
- No text matches a secret pattern, such as a key or a token.
- Every shape stays inside the slide.
- Core screenshots show at least 90 pixels per inch. Backup screenshots show between 90 and 110, so none is blown up too far.
- The cropped images are sharp enough, the `img/` folder stays under 15 MB, and every crop in `crops.json` has an image (and the reverse).
- The journey bar, the act labels and the slide numbers are right, and each backup slide points at the core slide it supports.

## Facts the deck uses

The numbers come from the lab runs of 2026-11-26 to 2026-12-04. The core story is the GitLab EE 19.6.2 update of 2026-12-04: bundle target-a-2026.12-1 (293 files, about 10.3 GB), imported on target A with 118 RPMs and 4 images. The November runner 19.6.1 run is in the backups. The Gate 1 trace figure (16 of 16 links pass) comes from the November runs. If a number changes, change it in `core.py` or `backup.py` and in the speaker notes together. A test checks some of them.
