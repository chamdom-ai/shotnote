# shotnote

**English** | [한국어](README.ko.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

Turn any reference video into a directing guide.

![Coffee pouring in slow motion cuts to a freeze-frame of a cup seen from above](docs/demo/coffee.webp)

Follow the dark circle in the foam. At the cut, the cup appears in the same spot. This excerpt from a 10-second coffee ad shows how shotnote slows the pour and freezes the match cut.

<sub>Mixkit · [Pour](https://mixkit.co/free-stock-video/filling-a-white-cup-of-coffee-236/) · [Cup](https://mixkit.co/free-stock-video/cup-of-coffee-on-top-of-coffee-beans-4992/)</sub>

<details>
<summary>Reuse the exported prompt keywords in a new scene</summary>

![The original shot, shotnote’s slow-motion guide and a new scene using the same techniques](docs/demo/shotnote.webp)

The first 3 seconds show the original clip. At 0:03, shotnote slows it down and explains the shot. At 0:09, we reuse the exported keywords in a moonlit forest. We made both clips by animating AI-generated stills with FFmpeg.

`slow zoom in, centered figure, strong backlight`

</details>

## Install

```sh
npx skills add chamdom-ai/shotnote
```

The [`skills`](https://github.com/vercel-labs/skills) installer needs Node.js 22.20 or later. It installs into the current project and asks which agents to set up. To choose yourself:

| For | Command |
| --- | --- |
| Claude Code | `npx skills add chamdom-ai/shotnote -a claude-code` |
| Codex | `npx skills add chamdom-ai/shotnote -a codex` |
| Cursor | `npx skills add chamdom-ai/shotnote -a cursor` |
| omp and other agents that read `.agents/skills/` | `npx skills add chamdom-ai/shotnote -a universal` |
| Several agents at once | `npx skills add chamdom-ai/shotnote -a claude-code -a codex` |
| Every project on this computer | Add `-g` to the Claude Code, Codex or Cursor command |
| No questions asked | Add `-y` |
| Copies instead of symlinks | Add `--copy` |

To look before installing, run `npx skills add chamdom-ai/shotnote --list`. To install without Node.js, copy the `skills/shotnote` folder into your agent's skills folder. Restart the agent if it does not see the new skill.

## What you get

shotnote is an [Agent Skill](https://agentskills.io). Give your coding agent a video and it takes the video apart shot by shot, then hands back `study.mp4`: the same video, which stops or goes into slow motion at the shots that need it. Text over the picture (a heads-up display, or HUD) tells you in plain words what directing went into the shot, and under that what each technique is called and what the name means.

It is for people with no film training: you like how a video looks, and you want to know what it is doing and how to ask for it.

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

The camera looks up and creeps closer, so he seems to grow more dangerous with every step.
TERMS  Low Angle (camera looks up at the subject)  ·  Dolly-In (the whole camera moves closer)
```

The same shot in a Korean guide:

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.
용어  로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)  ·  달리 인(Dolly-In: 카메라가 직접 다가가는 움직임)
```

You also get the video with the same HUD at its original speed, a glossary of the techniques it uses, and a prompt for each shot to paste into an AI video model.

## Requirements

| | Needed for |
| --- | --- |
| Python 3.10 or later | Everything. The scripts use only the standard library |
| `ffmpeg` and `ffprobe` | Everything |
| An agent that can open images | Reading the shots |
| [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) (optional) | Video URLs instead of local files |
| [Pillow](https://python-pillow.org) (optional) | Drawing the HUD on Windows or Linux when your ffmpeg has no libass |

Homebrew's default `ffmpeg` is built without libass, the library that draws subtitles. You do not have to reinstall it. shotnote uses libass when it finds an ffmpeg that has it, including Homebrew's separate `ffmpeg-full`. Otherwise it draws the HUD as images, with the system's text engine on macOS (nothing to install) or with Pillow (`python3 -m pip install pillow`) elsewhere. It also switches to images by itself when libass cannot draw something, such as an emoji or a variable font.

No API key or paid service is involved. The scripts work on your computer, and only a video URL makes them use the network. Your agent does look at still frames from the video, so its own model provider receives those.

## Use it

Ask your agent:

```text
Use shotnote on ~/Videos/perfume-ad.mp4
```

```text
Annotate this video with shotnote and explain it in Korean: https://example.com/watch/123
```

```text
In the shotnote guide for trailer.mp4, hold shot 12 on the frame where the sword lands, and play shot 15 at normal speed.
```

```text
I already broke this video down with reav, the folder is ./reav-out. Make the shotnote guide from it.
```

### What you get

Everything lands in `shotnote-out/<name>/`:

| File | What it is |
| --- | --- |
| `study.mp4` | The guide. Watch this first: it stops or slows down where a shot needs time |
| `annotated.mp4` | The same HUD on the video at its original speed, with the original sound |
| `glossary.md` | The techniques this video uses, each explained and listed with the shots that use it |
| `prompts.md` | A prompt for each shot, then the whole sequence as one shot list |
| `shots.json`, `keyframes/` | The detected shots, with a still and a first/middle/last strip for each |
| `annotations.json` | What the agent wrote. See [Change the guide](#change-the-guide) |

From a `glossary.md`:

````markdown
### Low Angle

**In short:** camera looks up at the subject

**What it is:** The camera looks up from below, so the person or thing seems big, strong or a little scary.

**Also called:** Low-Angle Shot, Upward Angle

**Seen in 1 of 8 shots:** 2 (00:02.00)

**Prompt keywords:**

```text
low-angle shot, camera looking up at the subject
```
````

In a Korean guide the same entry is headed `로우 앵글 (Low Angle)`, and its text is in Korean.

From a `prompts.md`:

````markdown
## Shot 3 · 00:03.50 – 00:04.00 · 0.50s · Fast cut

**Tags:** Close-Up · Hard Cut

**Why it works:** A sudden close-up pulls the viewer in and raises the tension at once.

```text
close-up, hard cut, shallow depth of field, 85mm
```
````

### Input: a video, or an analysis you already have

- **Standalone.** Start from a video file, or a URL if you have `yt-dlp`. shotnote finds the cuts with ffmpeg.
- **Integration.** Start from a folder another tool already wrote, and shotnote reuses its shot times and notes. You do not need the tool installed.

| Tool | The folder to pass holds |
| --- | --- |
| [reav](https://github.com/kunchenguid/reav) | `manifest.json`, `summary.md` and `measures/`, plus `board.json` when the reading was finished |
| [rea-video](https://github.com/JuneYaooo/rea-video), or another tool that writes the [VIDEO.md format](https://github.com/videomd/videomd/blob/main/docs/spec.md) | `VIDEO.md`, and from rea-video also `breakdown.json` and `report.md` |

The HUD goes on the source video, so have that file at hand. shotnote finds it by itself in two cases: the video is inside the folder, where reav keeps a copy, or rea-video analyzed it on this computer. Otherwise your agent asks you for it (`--video PATH` when you run the script yourself). shotnote does not open a video somewhere else only because the folder names it.

### How the guide stops and slows down

In `study.mp4` every shot does one of three things. Your agent chooses, shot by shot:

- **Play as it is**, when the shot is long enough to read the text and still watch the picture.
- **Freeze**, to look at one picture: a composition, a detail, a pose. The shot plays to its middle frame, stops there with a `FREEZE` badge until you have had time to read the text, and plays on. When another frame shows the point better, such as the moment of a hit, your agent stops the shot there instead. The hold is silent and lasts from 1.5 s to 10 s.
- **Slow motion**, to follow something that moves: a camera move, fast action, a transition. The whole shot plays slower, by default at half speed, with a badge that shows the speed: `0.5x SLOW`. The sound slows down with it and keeps its pitch. If the slowed shot is still too short to read, it also freezes, at the frame chosen in the same way.

When the agent leaves a shot open, a rule decides: a shot under 1.2 s is slowed if one of its techniques is a camera movement and frozen if not, and a longer shot plays as it is.

**Expect `study.mp4` to run several times as long as the original:** about four times for a video that cuts every second or two, because it stops to be read. It allows one second for every 30 Latin letters, or 15 Korean, Japanese or Chinese characters, in the explanation and the terms. To change the pace, render with `--read-speed`: 45 stops for less time, 20 for more. Shorter text in `annotations.json` makes it faster too.

`annotated.mp4` never stops or slows down. Timecodes, on the HUD and in the documents, are positions in the original video and in `annotated.mp4`. In `study.mp4`, which runs longer, look for a shot by its number.

### Change the guide

Ask your agent, or edit `annotations.json` yourself, then check it and render again. These fields decide what you see:

| Field | What it does |
| --- | --- |
| `explanation` | The sentence about the shot |
| `tags` | The two or three techniques in the term line, by their English names |
| `study_mode` | `normal`, `freeze` or `slow` |
| `freeze_at` | The moment to stop at, in seconds from the start of the original video. Leave it out to stop at the middle of the shot |
| `freeze_duration` | How many seconds a frozen or slowed shot stops. Leave it out, and the shot stops for as long as its text takes to read |
| `slow_factor` | How fast a slowed shot plays: `0.5` is half speed |
| `glossary` | One entry per technique, under the name used in `tags`: its `name` in your language, a short `meaning` for the HUD, and a longer `definition` for `glossary.md` |
| `prompt_keywords` | The prompt in `prompts.md`. Render with `--show-prompt` to see it on the video too |

[Data formats](skills/shotnote/references/data-formats.md) has every field and its limits.

### Run the scripts yourself

The agent's part is looking at the shots and writing `annotations.json`. The rest is five commands, run here from a clone of this repository:

```sh
# 1. Find the shots
python3 skills/shotnote/scripts/extract_shots.py video.mp4 -o shotnote-out/video

# 2. Write shotnote-out/video/annotations.json (format: skills/shotnote/references/data-formats.md)

# 3. Check it
python3 skills/shotnote/scripts/validate_annotations.py shotnote-out/video/annotations.json \
  --shots shotnote-out/video/shots.json

# 4. Render study.mp4, then annotated.mp4
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json --mode study
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json

# 5. Write glossary.md and prompts.md (last, because they name the videos you rendered)
python3 skills/shotnote/scripts/export_docs.py shotnote-out/video/annotations.json
```

All the options:

| Script | Option | Effect |
| --- | --- | --- |
| `extract_shots.py` | `-o OUTDIR` | Where the results go. `shotnote-out/<name>/` by default |
| | `--threshold FLOAT` | Cut sensitivity, 1.2 by default. Try 0.9 when cuts are missed all over the video, 2 when flashes or camera shake split shots |
| | `--min-shot SECONDS` | Shorter fragments join a neighboring shot. 0.2 by default |
| | `--add-cut SECONDS` | Start a new shot at this time. Repeatable |
| | `--remove-cut SECONDS` | Drop the cut nearest to this time, at most 0.5 s away. Repeatable. Every run starts from the detected cuts, so repeat the repairs you want to keep |
| | `--from {auto,video,reav,rea-video}` | Name the input type when it is not recognized |
| | `--video PATH` | The source video for an analysis folder |
| | `--keyframe-width PX` | Width of the stills. 640 by default |
| | `--no-strip` | Skip the first/middle/last strips |
| | `--ffmpeg PATH` | Use this ffmpeg |
| `validate_annotations.py` | `--shots SHOTS_JSON` | Also check that the annotations match these shots |
| | `--allow-partial` | Accept a file that skips shots |
| | `--taxonomy MD` | Check tags against another list of terms |
| | `--json` | Print the result as JSON |
| `render_overlay.py` | `-o OUT.mp4` | Another name or place for the result |
| | `--mode {overlay,study}` | `overlay` writes `annotated.mp4`, `study` writes `study.mp4`. `overlay` by default |
| | `--show-prompt` | Add the prompt keywords to the HUD. The study video does not stop longer for them, so lower `--read-speed` if you want to read them too |
| | `--study-auto {motion,freeze,slow,off}` | What `study` mode does with short shots that have no `study_mode`: slow the camera moves and freeze the rest, freeze all, slow all, or nothing. `motion` by default |
| | `--fast-threshold SECONDS` | Shots shorter than this count as short. 1.2 by default |
| | `--read-speed COLUMNS` | How much text you read in a second: 30 columns by default, which is 30 Latin letters or 15 Korean, Japanese or Chinese characters. A lower number makes the stops longer, up to 10 s each. With 0, frozen shots stop for `--freeze-duration`, and slowed shots stop only if they have a `freeze_duration` |
| | `--freeze-duration SECONDS` | The least a frozen shot stops when it has no `freeze_duration`. 1.5 by default |
| | `--slow-factor FACTOR` | How fast a slowed shot plays when it has no `slow_factor`. 0.5 by default; very short shots go slower |
| | `--font NAME_OR_PATH` | HUD font |
| | `--taxonomy MD` | Take the short meanings on the HUD, and which terms are camera movements, from another list |
| | `--renderer {auto,ass,coretext,pillow}` | Force one way of drawing the HUD: libass, macOS or Pillow |
| | `--crf N` | Video quality, 20 by default. Lower is better and larger |
| | `--keep-hud DIR` | Save the subtitle file or the HUD images here |
| | `--ffmpeg PATH` | Use this ffmpeg |
| `export_docs.py` | `-o OUTDIR` | Where the documents go. Beside the annotations by default |
| | `--taxonomy MD` | Take terms and definitions from another list |

Setting `SHOTNOTE_FFMPEG` to a path does the same as `--ffmpeg`. To use your own list of terms, pass the same file as `--taxonomy` to all three scripts that take it.

## Languages and fonts

The guide comes in the language you ask for, or the one you write in, with English as the fallback. Every technique keeps its English term beside the local name, because that is the word tutorials and video models use: `로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)`. Prompt keywords are always English. The headings and labels in `glossary.md` and `prompts.md` are Korean for Korean, and English for every other language.

### Output language

This README is available in [한국어](README.ko.md), [日本語](README.ja.md) and [简体中文](README.zh-CN.md). The guide itself can be written in any language; the scripts take no language option. The language comes from your request:

- **Choosing the language.** Your agent uses the language you name, otherwise the language you write in, otherwise English. To pick one, say so, for example "explain it in Japanese" or "make the guide in Simplified Chinese".
- **What the agent writes.** It writes each shot's `explanation` and the `glossary` entries in that language, and records it in the `language` field of `annotations.json` as a BCP 47 tag (`en`, `ko`, `ja`, `zh-CN`). The default is `en`. To change the language of a finished guide, have the agent rewrite those texts and `language`, then validate, render and export again.
- **What always stays English.** `tags` are standard English terms, and `prompt_keywords` are English in every language. On the HUD, `SHOT`, `FREEZE`, `SLOW` and `PROMPT` are always English.
- **Term line.** In a non-English guide the agent gives every tag a `glossary` entry, with the local `name` and a short `meaning`. The HUD shows `name(English term: meaning)`, or `English term (meaning)` when there is no local name. The label in front of the term line follows the language: `TERMS` in English, `용어` in Korean, `用語` in Japanese, and `TERMS` in every other language, Chinese included.
- **Documents.** `glossary.md` and `prompts.md` use Korean headings and labels when `language` is `ko`, and English ones for every other language. Technique names, definitions written in `glossary`, and the explanations are in the guide's language. When a non-English guide has no entry for a term, `glossary.md` falls back to the taxonomy's English definition and marks it as the English original. The shot list at the end of `prompts.md` is prompt text, so it is English in every language.
- **Fonts.** shotnote picks a font from `language` and from the scripts in the text, as listed below. If no installed font can draw a character, the render names it and exits with status 1; render again with `--font` and a font that has it.

shotnote tries these fonts in order and uses the first installed one that has every character in the text, or the one that lacks the fewest:

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| Korean | Pretendard, Pretendard Variable, Nanum Gothic, Apple SD Gothic Neo | Pretendard, Pretendard Variable, Malgun Gothic | Pretendard, Pretendard Variable, Noto Sans CJK KR, Noto Sans KR, NanumGothic |
| Japanese | Hiragino Sans, Hiragino Kaku Gothic ProN | Yu Gothic, Meiryo, MS Gothic | Noto Sans CJK JP, Noto Sans JP, IPAGothic, TakaoPGothic |
| Chinese | PingFang SC, Hiragino Sans GB, Heiti SC | Microsoft YaHei, SimHei | Noto Sans CJK SC, Noto Sans SC, WenQuanYi Zen Hei |
| Other | Helvetica Neue, Helvetica, Arial, Arial Unicode MS | Segoe UI, Arial, Nirmala UI, Leelawadee UI | Noto Sans, DejaVu Sans, Liberation Sans, Noto Sans CJK KR |

For Traditional Chinese (`zh-Hant`, `zh-TW`, `zh-HK`, `zh-MO`), it uses the Traditional version of those fonts where there is one. On Debian or Ubuntu, `sudo apt install fonts-noto-cjk` adds the Noto Sans CJK fonts.

To choose the font yourself, pass an installed font name or a file: `--font "Noto Sans CJK KR"` or `--font ~/fonts/MyFont.otf`. If no font can draw some character, the render says which one and exits with status 1.

## How it works

```text
video file or URL            reav / rea-video folder
        │                              │
        └──────────────┬───────────────┘
                       ▼
              extract_shots.py          find the cuts, or import them
                       │                → shots.json, keyframes/
                       ▼
              your agent looks          reads each shot's stills, names the techniques,
              at every shot             explains them, chooses where to stop or slow down
                       │                → annotations.json
                       ▼
              validate_annotations.py   checks every field, names what to fix
                       │
                       ▼
              render_overlay.py         draws the HUD, stops and slows the study video
                       │                → study.mp4, annotated.mp4
                       ▼
              export_docs.py            collects the terms and the prompts
                                        → glossary.md, prompts.md
```

The terms come from one [cinematography taxonomy](skills/shotnote/references/cinematography-taxonomy.md), which gives each a short meaning, a plain explanation and matching prompt keywords. The two JSON files are specified in [data formats](skills/shotnote/references/data-formats.md).

## Limits

- **Cut detection makes mistakes.** It can miss a subtle cut, and can split a shot at a flash or a camera shake. The agent checks the stills of every shot; `--add-cut` and `--remove-cut` fix single boundaries, and `--threshold` is for cuts missed or invented all over the video. Short dissolves and fades are found. Dissolves longer than about 1 s usually are not, at any setting, and neither are most wipes, slides and iris transitions; mark those with `--add-cut`.
- **Stills cannot prove a camera move.** The agent sees a few frames per shot, not the motion between them. A push-in and a zoom can look the same.
- **Slow motion repeats frames.** shotnote does not invent pictures between them, so the slower a shot plays, the more it steps from frame to frame.
- **The study video needs temporary disk space.** While it renders, its sound is stored uncompressed: about 1.4 GB for an hour of stereo. The space is free again afterwards. Set `TMPDIR` to use another disk.
- **A long term line is cut short.** When the techniques of a shot do not fit under the explanation, they are drawn smaller, and then the last ones are left out on the video. `glossary.md` and `prompts.md` still have them.
- **Sound is not analyzed.** A cut that lands on the beat is not recognized as one.
- **The reading is an interpretation.** It explains the effect a shot is likely to have, not what the director had in mind.
- **Prompt keywords describe a look.** Results vary between video models, and a lens in a prompt is a style to ask for, not a measurement.

## Responsible use

shotnote is for analysis and learning. Respect copyright and the terms of the platform a video comes from, and only download what you are allowed to. Both videos contain the original footage, so do not redistribute annotated copies of other people's videos without their permission. Take the technique, and make your own pictures with it.

## Repository layout

```text
skills/shotnote/
  SKILL.md                        the workflow the agent follows
  references/
    cinematography-taxonomy.md    terms, plain explanations, prompt keywords
    data-formats.md               shots.json and annotations.json
  scripts/
    extract_shots.py              video or analysis folder → shots.json
    validate_annotations.py       checks both JSON files
    render_overlay.py             annotations → study.mp4, annotated.mp4
    export_docs.py                annotations → glossary.md, prompts.md
    importers/                    readers for reav and rea-video folders
tests/                            unittest suites and a synthetic sample video
```

The other files in `scripts/` are modules these four share.

## Development

```sh
python3 -m unittest discover -s tests -v                       # everything
python3 -m unittest discover -s tests -p 'test_study.py' -v    # one file
```

The tests need only Python and ffmpeg. They build their sample video from ffmpeg's test sources. The tests of the Pillow renderer are skipped when Pillow is not installed.

To test both ways of drawing the HUD when your own ffmpeg has no libass, put a build that has it at `.tools/ffmpeg/ffmpeg`, with `ffprobe` beside it. Git ignores the folder and the tests pick it up. `SHOTNOTE_FFMPEG=/path/to/ffmpeg` overrides it.

To try your checkout in an agent, run `npx skills add /path/to/shotnote` from another project.

## License

[MIT](LICENSE)
