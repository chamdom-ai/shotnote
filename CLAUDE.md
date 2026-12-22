# shotnote

An Agent Skill that turns any reference video into an annotated learning video: a per-shot HUD of directing terms, a plain explanation and AI-video prompt keywords, plus `glossary.md` and `prompts.md`.

## Stack

- Python 3.10+ standard library only, plus the `ffmpeg`/`ffprobe` binaries. `yt-dlp` and Pillow are optional at runtime.
- No package manager, no build step. The skill ships as plain files under `skills/shotnote/`.

## Commands

- All tests: `python3 -m unittest discover -s tests -v`
- One file: `python3 -m unittest discover -s tests -p 'test_render_overlay.py' -v`
- Keep test output for inspection: `SHOTNOTE_TEST_OUT=.tmp-test/run python3 -m unittest discover -s tests -v`
- A script's interface: `python3 skills/shotnote/scripts/<name>.py --help`

## Layout

- `skills/shotnote/SKILL.md`: the workflow an agent follows.
- `skills/shotnote/references/`: `data-formats.md` (the `shots.json` / `annotations.json` schemas, the single source of truth) and `cinematography-taxonomy.md` (terms, plain explanations, prompt keywords; parsed by `_common.load_taxonomy`).
- `skills/shotnote/scripts/`: `extract_shots.py`, `validate_annotations.py`, `render_overlay.py`, `export_docs.py`, and the modules they share.
- `tests/`: `unittest` suites. `make_sample_video.py` builds the synthetic clip from ffmpeg test sources, so no media is checked in.

## Done means

- The test files covering the change pass, and the end-to-end test passes when a script's behaviour changed.
- A change to the HUD is checked by extracting frames from a rendered video and reading them.
- A change to a schema updates `data-formats.md`, `validate_annotations.py` and their tests together.

## Project rules

- Scripts find ffmpeg only through `_common.find_ffmpeg`. Rendering must keep working with an ffmpeg that has no libass (the default Homebrew build): the PNG renderer is the fallback, not an afterthought.
- A libass-enabled ffmpeg for development can live at `.tools/ffmpeg/ffmpeg` (git-ignored); the tests pick it up, or set `SHOTNOTE_FFMPEG`.
- Exit status: `0` success, `1` invalid input data, `2` usage or environment problem. Foreseeable failures print one actionable line, never a traceback.
- User text reaches ASS files, ffmpeg filter graphs and Markdown; treat every string as hostile to those formats.
- Technique terms and prompt keywords are always English; explanations follow the requested language.
- Scratch output goes under `.work/` or `.tmp-test/`, both git-ignored.
