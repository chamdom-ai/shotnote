# Where this fixture comes from

A real rea-video breakdown of the synthetic clip from `tests/make_sample_video.py` (1280x720, 30 fps, 10 s), cut down
to the parts shotnote reads. The text was written by rea-video's own code; nothing here was typed in by hand except the
two inputs listed below.

| | |
|---|---|
| rea-video | commit `80deb2b46c09242aa3bf20fcd2ba65beb84c0345` (2026-12-21), package version 0.1.0, <https://github.com/JuneYaooo/rea-video>, Apache-2.0 |
| VIDEO.md | spec format version `videomd: 1`; `videomd` package 1.2.0, commit `083722191572ec00710c6eb69a9351809ed443ce`, <https://github.com/videomd/videomd>, Apache-2.0 |
| Models | None hosted. rea-video ran offline, with only its local face detector |

## Commands

```sh
rea-video survey sample.mp4 -o out           # answered from its contact sheets, repeated until "done"
rea-video decompose sample.mp4 -o out --lang en --no-vlm --no-ocr --no-stems --no-asr --no-speakers --no-moments
rea-video review out                         # writes review_answers.json, filled in from the frames
rea-video apply-review out --by agent
videomd check out                            # "conforms to VIDEO.md 1", before trimming
```

## Inputs written by hand

- **The cut list.** On its own, rea-video finds 6 of the 8 shots: it reads the two flat-colour shots as fades. The cuts in
  `out/survey/timeline.json` were set to the clip's real ones (2.0, 3.5, 4.0, 4.4, 5.0, 7.0, 7.8 s) before `decompose`,
  which takes its shots from that file. The false fades survive as `transition_in` of shots 3 and 7.
- **The review answers.** What an agent fills in after looking at the frames: descriptions, story roles, prompts.

## What was cut

- `breakdown.json`: per-shot measurements (`features`, `overlay`, `deterministic`, `motion`, `keyframes` …) and the
  whole-video sections. Every key that is left has the value rea-video wrote.
- `report.md`: "Part two · Remake plan".
- `video/`: every topic file except `timeline.md`. `VIDEO.md` still lists them in its map.
- `shots/`: only the first still of each shot, scaled to 320x180. The shot files still name the contact sheets and last
  frames, so the folder no longer passes `videomd check`.

## Which upstream files define the format

| Fixture file | Written by | Defined in |
|---|---|---|
| `VIDEO.md`, `video/timeline.md`, `video/shots/*.md` | `rea_video/videomd.py` (`write`, `_card`, `timeline_line`, `_shot_file`) | `docs/spec.md` sections 2 to 4, 7 and 8 of the videomd repository, `schema/videomd-1.schema.json` |
| `breakdown.json` | `rea_video/pipeline.py` (`decompose`, `finalize`), `rea_video/shots.py` (`Shot.to_dict`), `rea_video/util.py` (`_portable_breakdown`) | schema name `rea_video.breakdown.v1`; no published schema |
| `report.md` | `rea_video/report.py` (`_shotlist_md`, `_appendix_md`, `_shot_detail_md`) | no published schema |
| `shots/shot_NNN_first.jpg` | `rea_video/pipeline.py` (`decompose`) | |
