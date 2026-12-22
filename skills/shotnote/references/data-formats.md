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
      "tags": ["Low Angle", "Dolly-In", "Hard Cut"],
      "explanation": "로우 앵글(Low Angle)로 천천히 다가가 인물이 크고 위압적으로 느껴지게 한다.",
      "prompt_keywords": "low-angle dolly-in, golden hour rim light, 35mm"
    }
  ],
  "glossary": {
    "Low Angle": "카메라를 눈높이보다 낮게 두고 올려다보는 구도. 인물이 크고 강해 보인다."
  }
}
```

| Field | Type | Rule |
| --- | --- | --- |
| `schema_version` | integer | `1` |
| `language` | string | Language of `explanation` and `glossary` values as a BCP 47 tag (`en`, `ko`, `ja`, `pt-BR`). Defaults to `en`. Also sets the headings and labels of `glossary.md` and `prompts.md`: Korean for `ko`, English for any other language |
| `title` | string | Optional. Shown in the exported documents |
| `shots[].shot_id` | integer | The `shot_id` from `shots.json` |
| `shots[].start`, `shots[].end` | number | Copied from `shots.json` (within 0.05 s) |
| `shots[].tags` | array of 2 or 3 strings | Standard English terms in Title Case from `cinematography-taxonomy.md`, the most telling first. 1 to 40 characters each: ASCII letters, digits, spaces and `-/'.&+()`. No duplicates; another name for the same term (`CU`, `Close-Up`) counts as one |
| `shots[].explanation` | string | One plain sentence, in `language`, on why the shot is made this way and what the viewer feels. One line. English terms stay in English, in parentheses after a localized word when the language is not English. Up to 200 display columns (a CJK character counts as 2); up to about 110 fits two HUD lines on a 16:9 video, longer text can take a third |
| `shots[].prompt_keywords` | string | English only (printable ASCII), comma-separated, ready to paste into an AI video model. One line, up to 200 characters |
| `glossary` | object | Optional. Tag → one-line definition in `language`. Overrides the English definition from the taxonomy in `glossary.md`; give one for every tag when `language` is not `en`, and for any tag the taxonomy does not list |

Every shot in `shots.json` gets an entry. Entries may be listed in any order but must not overlap in time. Explanations and definitions contain no control characters (tabs and line breaks included). `validate_annotations.py --allow-partial` accepts a file that skips shots; the HUD is then blank over the skipped ones.

## Checking

```sh
python3 scripts/validate_annotations.py annotations.json --shots shots.json
```

Exit status `0` means valid (warnings may still print), `1` means errors were found, `2` means a file could not be read. Each message names the field, for example `shot 3 (shots[2].tags): expected 2 or 3 tags, got 5`: first the `shot_id`, which the HUD and the stills show, then the JSON path, which counts from 0. Fix every error and run it again; `render_overlay.py` and `export_docs.py` refuse an invalid file.
