# shotnote

Turn any reference video into a lesson on how it was shot.

shotnote is an [Agent Skill](https://agentskills.io). Give your coding agent a video and it takes the video apart shot by shot, then hands back `annotated.mp4`: the same video with a heads-up display (HUD) burned in. For every shot the HUD names the framing, camera movement, lighting or editing technique, says in one plain sentence why it was made that way, and shows English keywords you can paste into an AI video model.

It is for people with no film training: you like how a video looks, and you want to know what it is doing and how to ask for it.

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ SHOT 02/03   00:04.20 – 00:07.00 · 2.80s         Low Angle  ·  Dolly-In  │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│                              (your video)                                │
│                                                                          │
├──────────────────────────────────────────────────────────────────────────┤
│ The camera looks up and creeps closer, so he seems to grow more          │
│ dangerous with every step.                                               │
│ PROMPT  low-angle medium shot, slow dolly-in, hard side light, 35mm lens │
└──────────────────────────────────────────────────────────────────────────┘
```

## Demo

> **Placeholder: the demo has not been recorded yet.** It will show a few seconds of a real video, before and after, from these files:
>
> | Before | After |
> | --- | --- |
> | `docs/demo/before.gif` | `docs/demo/after.gif` |

<!-- When both files exist, replace the block above with:
| Before | After |
| --- | --- |
| ![The original clip](docs/demo/before.gif) | ![The same clip with the shotnote HUD](docs/demo/after.gif) |
Use footage you have the right to publish.
-->

## Install

```sh
npx skills add <owner>/shotnote
```

The [`skills`](https://github.com/vercel-labs/skills) installer needs Node.js 22.20 or later. It installs into the current project and asks which agents to set up. To choose yourself:

| For | Command |
| --- | --- |
| Claude Code | `npx skills add <owner>/shotnote -a claude-code` |
| Codex | `npx skills add <owner>/shotnote -a codex` |
| Cursor | `npx skills add <owner>/shotnote -a cursor` |
| omp and other agents that read `.agents/skills/` | `npx skills add <owner>/shotnote -a universal` |
| Several agents at once | `npx skills add <owner>/shotnote -a claude-code -a codex` |
| Every project on this computer | Add `-g` to the Claude Code, Codex or Cursor command |
| No questions asked | Add `-y` |
| Copies instead of symlinks | Add `--copy` |

To look before installing, run `npx skills add <owner>/shotnote --list`. To install without Node.js, copy the `skills/shotnote` folder into your agent's skills folder. Restart the agent if it does not see the new skill.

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
Use shotnote on trailer.mp4. The cuts are very fast, so pause on them.
```

```text
I already broke this video down with reav, the folder is ./reav-out. Make the annotated video from it.
```

### What you get

Everything lands in `shotnote-out/<name>/`:

| File | What it is |
| --- | --- |
| `annotated.mp4` | The video with the HUD burned in |
| `study.mp4` | The version that pauses on fast shots, when you ask for it |
| `glossary.md` | The techniques this video uses, each defined and listed with the shots that use it |
| `prompts.md` | A prompt for each shot, then the whole sequence as one shot list |
| `shots.json`, `keyframes/` | The detected shots, with a still and a first/middle/last strip for each |
| `annotations.json` | What the agent wrote. Edit it and render again to change the HUD |

From a `glossary.md`:

````markdown
### Low Angle

**What it is:** The camera looks up from below, so the person or thing seems big, strong or a little scary.

**Also called:** Low-Angle Shot, Upward Angle

**Seen in 1 of 3 shots:** 2 (00:04.20)

**Prompt keywords:**

```text
low-angle shot, camera looking up at the subject
```
````

From a `prompts.md`:

````markdown
## Shot 2 · 00:04.20 – 00:07.00 · 2.80s

**Tags:** Low Angle · Dolly-In

**Why it works:** The camera looks up and creeps closer, so he seems to grow more dangerous with every step.

```text
low-angle medium shot, slow dolly-in, hard side light, 35mm lens, cold blue shadows, tense mood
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

### Playback: overlay or study

- **`overlay`** (default) keeps the original speed and length, and writes `annotated.mp4`.
- **`study`** is for fast cutting, and writes `study.mp4`. Each shot shorter than 1.2 s pauses on its middle frame for 1.5 s with a `FREEZE` badge, so you can read the HUD, and then plays on.

### Run the scripts yourself

The agent's part is looking at the shots and writing `annotations.json`. The rest is four commands, run here from a clone of this repository:

```sh
# 1. Find the shots
python3 skills/shotnote/scripts/extract_shots.py video.mp4 -o shotnote-out/video

# 2. Write shotnote-out/video/annotations.json (format: skills/shotnote/references/data-formats.md)

# 3. Check it
python3 skills/shotnote/scripts/validate_annotations.py shotnote-out/video/annotations.json \
  --shots shotnote-out/video/shots.json

# 4. Render annotated.mp4 (add --mode study for study.mp4)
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
| | `--mode {overlay,study}` | Playback mode. `overlay` by default |
| | `--freeze-threshold SECONDS` | `study` mode pauses shots shorter than this. 1.2 by default |
| | `--freeze-duration SECONDS` | How long it pauses. 1.5 by default |
| | `--font NAME_OR_PATH` | HUD font |
| | `--renderer {auto,ass,coretext,pillow}` | Force one way of drawing the HUD: libass, macOS or Pillow |
| | `--crf N` | Video quality, 20 by default. Lower is better and larger |
| | `--keep-hud DIR` | Save the subtitle file or the HUD images here |
| | `--ffmpeg PATH` | Use this ffmpeg |
| `export_docs.py` | `-o OUTDIR` | Where the documents go. Beside the annotations by default |
| | `--taxonomy MD` | Take terms and definitions from another list |

Setting `SHOTNOTE_FFMPEG` to a path does the same as `--ffmpeg`.

## Languages and fonts

Explanations and definitions come in the language you ask for, or the one you write in, with English as the fallback. Technique names and prompt keywords stay in English, because those are the words video models and tutorials use. In other languages the English term follows in parentheses: `로우 앵글(Low Angle)`. The headings and labels around them in `glossary.md` and `prompts.md` are Korean for Korean, and English for every other language.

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
              your agent looks          reads each shot's stills, picks 2 or 3
              at every shot             techniques, writes the explanation
                       │                → annotations.json
                       ▼
              validate_annotations.py   checks every field, names what to fix
                       │
                       ▼
              render_overlay.py         draws the HUD into the video
                       │                → annotated.mp4 or study.mp4
                       ▼
              export_docs.py            collects the terms and the prompts
                                        → glossary.md, prompts.md
```

The terms come from one [cinematography taxonomy](skills/shotnote/references/cinematography-taxonomy.md), which gives each a plain explanation and matching prompt keywords. The two JSON files are specified in [data formats](skills/shotnote/references/data-formats.md).

## Limits

- **Cut detection makes mistakes.** It can miss a subtle cut, and can split a shot at a flash or a camera shake. The agent checks the stills of every shot; `--add-cut` and `--remove-cut` fix single boundaries, and `--threshold` is for cuts missed or invented all over the video. Short dissolves and fades are found. Dissolves longer than about 1 s usually are not, at any setting, and neither are most wipes, slides and iris transitions; mark those with `--add-cut`.
- **Stills cannot prove a camera move.** The agent sees a few frames per shot, not the motion between them. A push-in and a zoom can look the same.
- **Sound is not analyzed.** A cut that lands on the beat is not recognized as one.
- **The reading is an interpretation.** It explains the effect a shot is likely to have, not what the director had in mind.
- **Prompt keywords describe a look.** Results vary between video models, and a lens in a prompt is a style to ask for, not a measurement.

## Responsible use

shotnote is for analysis and learning. Respect copyright and the terms of the platform a video comes from, and only download what you are allowed to. `annotated.mp4` contains the original footage, so do not redistribute annotated copies of other people's videos without their permission. Take the technique, and make your own pictures with it.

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
    render_overlay.py             annotations → annotated.mp4 or study.mp4
    export_docs.py                annotations → glossary.md, prompts.md
    importers/                    readers for reav and rea-video folders
tests/                            unittest suites and a synthetic sample video
```

The other files in `scripts/` are modules these four share.

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests need only Python and ffmpeg. They build their sample video from ffmpeg's test sources, so there is no video in the repository. The tests of the Pillow renderer are skipped when Pillow is not installed.

To test both ways of drawing the HUD when your own ffmpeg has no libass, put a build that has it at `.tools/ffmpeg/ffmpeg`, with `ffprobe` beside it. Git ignores the folder and the tests pick it up. `SHOTNOTE_FFMPEG=/path/to/ffmpeg` overrides it.

To try your checkout in an agent, run `npx skills add /path/to/shotnote` from another project.

## License

[MIT](LICENSE)
