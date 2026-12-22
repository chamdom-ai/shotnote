# reav_sample

A real [reav](https://github.com/kunchenguid/reav) analysis of the synthetic clip from
`tests/make_sample_video.py` (10 s, 30 fps, 8 shots), trimmed to the files `importers/reav.py` reads.

- Upstream commit: `47d114553590e635e307c5e730adf52bfeeb77f6` (2026-12-16), MIT License
- Generated on macOS with ffmpeg 8.1.2. No file was edited after reav wrote it.

## How it was made

`S` is `skills/reav/scripts` in the upstream checkout, `E` a new folder. `sample.srt` beside the clip
held the three caption lines now in `measures/transcript.json`.

```sh
python3 tests/make_sample_video.py sample.mp4
uv run "$S/fetch.py" "$E" -- sample.mp4
uv run "$S/measure.py" "$E"
uv run "$S/extra.py" "$E" motion
uv run "$S/look.py" "$E" frame 1.0 --jpeg --max-edge 320     # and 2.75 3.75 4.2 4.7 6.0 7.4
uv run "$S/look.py" "$E" frame 8.0 --crop 900 200 200 200
uv run "$S/look.py" "$E" strip 3.9 5.1
uv run "$S/claims.py" "$E" add < claims.jsonl                # then one `verdict` call per claim
uv run "$S/claims.py" "$E" audit
uv run "$S/board.py" "$E"
```

| Files | Origin |
| --- | --- |
| `manifest.json`, `summary.md`, `measures/*`, `sheets/*`, `frames/*` | Written by reav's scripts |
| `claims.jsonl`, `board.json` | Text written by hand in the role of the agent, as reav's workflow expects, and accepted by `claims.py` and `board.py`. Claim `C5` is wrong on purpose and carries the verdict `contradicted` |

Left out: `media/video.mp4`, the overview sheet, the strip, the other stills, `.reav-files`,
`index.html`, `teardown.md` and the measurements the importer does not read.

## Where the format is defined

Paths are relative to `skills/reav/` in the upstream repository.

| File | Written by | Documented in |
| --- | --- | --- |
| `manifest.json` | `scripts/fetch.py` (`fetch`), `scripts/measure.py`, `scripts/summary.py` (`pack`) | `references/evidence.md`, "Kept files" |
| `measures/shots.json`, `measures/edits.json` | `scripts/cuts.py` (`build_shots`, `write`), `scripts/visual.py` (`scenes`) | `references/evidence.md`, "Kept files" |
| `summary.md` | `scripts/summary.py` (`write_summary`) | `references/evidence.md`, "Kept files" |
| `measures/transcript.json` | `scripts/transcript.py`, `scripts/summary.py` (`speech_files`) | `references/evidence.md`, "Kept files" |
| `measures/motion.json` | `scripts/extra.py`, `scripts/perception.py` (`motion`) | `references/perception.md` |
| `measures/chapters.json` | `scripts/fetch.py` (`fetch`) | `references/evidence.md`, "Kept files" |
| `sheets/shots.json` | `scripts/pictures.py` (`shot_sheets`) | `references/evidence.md`, "Kept files" |
| `frames/*` | `scripts/look.py`, `scripts/pictures.py` (`extract`) | `SKILL.md`, "Answer, then drill" |
| `claims.jsonl` | `scripts/claims.py` | `references/evidence.md`, "Writing and reading claims" |
| `board.json` | the agent, checked by `scripts/board.py` (`content`) | `references/evidence.md`, "Board input" |
