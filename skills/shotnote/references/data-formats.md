# shotnote data formats

Two JSON files carry a video through the pipeline. `extract_shots.py` writes `shots.json`; the agent writes `annotations.json`; `validate_annotations.py` checks both. All times are seconds from the start of the source video.

## shots.json

Written by `extract_shots.py` in every input mode. Paths inside it are relative to the folder that holds `shots.json` unless absolute.

```json
{
  "schema_version": 1,
  "source": {
    "mode": "standalone",
    "video": "source.mp4",
    "url": null,
    "import_path": null
  },
  "video": { "duration": 10.0, "width": 1280, "height": 720, "fps": 30.0, "has_audio": true },
  "detection": { "method": "relative-change", "threshold": 1.2, "min_shot": 0.2, "soft_transitions": [], "added_cuts": [], "removed_cuts": [] },
  "shots": [
    {
      "shot_id": 1,
      "start": 0.0,
      "end": 2.0,
      "duration": 2.0,
      "keyframe": "keyframes/shot_001.jpg",
      "strip": "keyframes/shot_001_strip.jpg",
      "hints": { "description": "wide shot of a harbor at dawn" }
    }
  ]
}
```

| Field | Type | Rule |
| --- | --- | --- |
| `schema_version` | integer | `1` |
| `source.mode` | string | `standalone`, `reav` or `rea-video` |
| `source.video` | string or null | The video file, when one is known |
| `source.url`, `source.import_path` | string or null | Optional. The URL a video was downloaded from; the imported analysis folder |
| `video.duration` | number or null | Null only when an imported analysis came without a video file |
| `video.width`, `video.height`, `video.fps`, `video.has_audio` | number / boolean or null | Display size, after pixel aspect ratio and rotation |
| `detection` | object | Optional record of how the shots were found. `soft_transitions` lists the start times of boundaries that are dissolves or fades rather than hard cuts; `added_cuts` and `removed_cuts` list the boundaries repaired with `--add-cut` and `--remove-cut` |
| `shots` | array | At least one shot, ordered by `start`, never overlapping |
| `shots[].shot_id` | integer | `1, 2, 3 …` with no gaps |
| `shots[].start`, `shots[].end` | number | `0 <= start < end`; `end` is exclusive |
| `shots[].duration` | number | `end - start` |
| `shots[].keyframe` | string or null | Representative still from the middle of the shot |
| `shots[].strip` | string or null | Optional. Start, middle and end frames side by side, for reading camera movement |
| `shots[].hints` | object | Optional. What an imported analysis already said about the shot, as string values |

## annotations.json

Written by the agent, one entry per shot in `shots.json`.

```json
{
  "schema_version": 1,
  "language": "ko",
  "shots": [
    {
      "shot_id": 1,
      "start": 0.0,
      "end": 2.0,
      "tags": ["Low Angle", "Dolly-In"],
      "explanation": "카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.",
      "prompt_keywords": "low-angle dolly-in, golden hour rim light, 35mm",
      "study_mode": "slow",
      "slow_factor": 0.5
    }
  ],
  "glossary": {
    "Low Angle": {
      "name": "로우 앵글",
      "meaning": "카메라를 낮춰 올려다보는 구도",
      "definition": "카메라를 눈높이보다 낮게 두고 올려다보는 구도. 인물이 크고 강해 보인다."
    },
    "Dolly-In": { "name": "달리 인", "meaning": "카메라가 통째로 다가가는 움직임" }
  }
}
```

On the video this shot reads:

```text
SHOT 01/12   00:00.00 – 00:02.00 · 2.00s                                   ▶ 0.5x SLOW
카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.
용어  로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)  ·  달리 인(Dolly-In: 카메라가 통째로 다가가는 움직임)
```

The top line is the top bar; the badge on its right shows only in `study.mp4`, while a shot is held or slowed. The other two lines are the bottom bar. `prompt_keywords` go to `prompts.md`, and onto the video only with `render_overlay.py --show-prompt`.

`study.mp4` keeps a held or slowed shot on screen until its two bottom lines can be read, at 30 display columns a second (15 Korean characters or 30 Latin letters; `render_overlay.py --read-speed` changes it). This shot's text is 182 columns, about 6.1 s; slowed to half speed it lasts 4 s, so it is also held at its middle frame for the missing 2.1 s.

| Field | Type | Rule |
| --- | --- | --- |
| `schema_version` | integer | `1` |
| `language` | string | Language of `explanation` and `glossary` values as a BCP 47 tag (`en`, `ko`, `ja`, `pt-BR`). Defaults to `en`. Also sets the headings and labels of `glossary.md` and `prompts.md`: Korean for `ko`, English for any other language |
| `title` | string | Optional. Shown in the exported documents |
| `shots[].shot_id` | integer | The `shot_id` from `shots.json` |
| `shots[].start`, `shots[].end` | number | Copied from `shots.json` (within 0.05 s) |
| `shots[].tags` | array of 2 or 3 strings | Standard English terms in Title Case from `cinematography-taxonomy.md`, the most telling first. 1 to 40 characters each: ASCII letters, digits, spaces and `-/'.&+()`. No duplicates; another name for the same term (`CU`, `Close-Up`) counts as one |
| `shots[].explanation` | string | One plain sentence, in `language`, on what directing went into the shot and what it makes the viewer see or feel. One line. The term line below it names the techniques, so the sentence describes them in everyday words. Up to 200 display columns (a CJK character counts as 2); up to about 110 fits two HUD lines on a 16:9 video, longer text can take a third |
| `shots[].prompt_keywords` | string | English only (printable ASCII), comma-separated, ready to paste into an AI video model. One line, up to 200 characters |
| `shots[].study_mode` | string | Optional. What `study.mp4` does with the shot: `normal` plays it as it is; `freeze` plays it and holds one frame, the middle one unless `freeze_at` names another; `slow` plays the whole shot slowed down, and also holds that frame when the slowed shot is over before its text can be read. Without it, a shot shorter than 1.2 s is slowed when a tag names a camera movement and held otherwise, and longer shots play as they are |
| `shots[].slow_factor` | number | Optional, only with `"study_mode": "slow"`. Playback speed, from 0.1 up to but not including 1 (`0.5` is half speed). Without it: the fastest of 0.5, 0.4, 0.3 and 0.25 that keeps the shot on screen for 1.5 s (`render_overlay.py --slow-factor` changes where that starts) |
| `shots[].freeze_duration` | number | Optional, only with `"study_mode": "freeze"` or `"slow"`. Seconds the frame is held, above 0 and up to 10. Leave it out and the hold is as long as reading the shot's text takes: at least 1.5 s for `freeze` (or `render_overlay.py --freeze-duration`), and for `slow` whatever the slowed shot leaves missing (at least 1 s), or no hold when under 0.5 s is missing |
| `shots[].freeze_at` | number | Optional, only with `"study_mode": "freeze"` or `"slow"`. The moment to hold, in seconds on the video's clock like `start` and `end`: from the shot's `start` up to but not including its `end`. The frame on screen at that time is the one held. Without it: the shot's middle frame, the one in `keyframes/shot_NNN.jpg` |
| `glossary` | object | Optional. Tag → what the HUD and `glossary.md` say about the term, in `language`. Give an entry for every tag when `language` is not `en`, and for any tag the taxonomy does not list. Write it under the tag as used in `tags`; a tag without its own entry uses the one under the term's standard name, never one under another name of the term. Each key appears once. An English guide without an entry uses the taxonomy's wording |
| `glossary[tag].name` | string | Optional. What the term is called in `language` (`로우 앵글`). Up to 30 display columns. Leave it out when the language uses the English term as it is |
| `glossary[tag].meaning` | string | Optional. A few plain words on what the term is, with no full stop (`카메라를 낮춰 올려다보는 구도`). Shown on the HUD right after the term, so keep it to about 30 display columns; the limit is 50 |
| `glossary[tag].definition` | string | Optional. A one-line definition for `glossary.md`, when it should say more than `meaning`. Keep it to 200 display columns |

A `glossary` value may also be a plain string, which is the same as an object with only `definition`.

The HUD's term line shows a shot's tags in order as `name(Tag: meaning)`: `Tag (meaning)` when there is no `name`, and the tag alone when there is neither. A term line longer than 150 display columns (two HUD lines on a 16:9 video) is drawn smaller, and loses terms from its end when that is not enough, so put the most telling tag first and keep meanings short.

Every shot in `shots.json` gets an entry. Entries may be listed in any order but must not overlap in time. Explanations and definitions contain no control characters (tabs and line breaks included). `validate_annotations.py --allow-partial` accepts a file that skips shots; the HUD is then blank over the skipped ones.

## Checking

```sh
python3 scripts/validate_annotations.py annotations.json --shots shots.json
```

Exit status `0` means valid (warnings may still print), `1` means errors were found, `2` means a file could not be read. Each message names the field, for example `shot 3 (shots[2].tags): expected 2 or 3 tags, got 5`: first the `shot_id`, which the HUD and the stills show, then the JSON path, which counts from 0. Fix every error and run it again; `render_overlay.py` and `export_docs.py` refuse an invalid file.
