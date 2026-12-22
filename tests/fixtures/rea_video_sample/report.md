# How this video was made: sample.mp4

**In one line**: A 10-second reel of generated test patterns, cut faster in the middle and slower at the end.
**How it was made**: code / template render 100%

- 0:10 · horizontal 16:9 · 8 shots, 1.2s each on average
- Confidence 94%, based on: tool measurements + AI assistant reviewed 8 shots
- ⚠️ 1 points are uncertain, see “Open questions”

![storyboard](storyboard.jpg)

# Part one · Breakdown: how this video is built

## What makes it work

- **The hook**: It opens on the only picture with several moving parts.
- Three cuts within one second (3.5 to 4.4 s) after a plain pause make the middle feel fast

## Production pipeline at a glance

| Stage | What this video uses | Remake approach |
|---|---|---|
| **Base picture** | code / template render 8 shots (100%) | screen recording / motion graphics in code |
| **Packaging** | no overlaid subtitles, styled text or stickers | none needed |
| **Sound** | — | — |

## Content and structure

- The narrative line below comes from reading each shot; no spoken dialogue or overlaid subtitles

**Narrative line**

Keep this line in a remake: same order, same job at each step, with the point refilled from your own cases, numbers and material, so it is more than a change of subject.

| Time | Shots | Job | What it says |
|---|---|---|---|
| 0.0–2.0s | #1 | grab attention | Open on the busiest picture |
| 2.0–3.5s | #2 | set the scene | Pause on plain colour |
| 3.5–4.0s | #3 | add information | Show the reference pattern |
| 4.0–4.4s | #4 | turn | Break the pattern with an organic shape |
| 4.4–5.0s | #5 | add information | Show the three primary colours |
| 5.0–7.0s | #6 | set the mood | Rest on a warm colour |
| 7.0–7.8s | #7 | add information | Show brightness and colour ramps |
| 7.8–10.0s | #8 | deliver the conclusion | Close on a counter |

## Shot list

| # | Frame | Time | What it says | Picture | Camera |
|---|---|---|---|---|---|
| 1 | ![#1](shots/shot_001_first.jpg) | 0:00.0 · 2.0s | grab attention: Open on the busiest picture | Full-frame colour bars in red, green, yellow, blue, magenta … | smooth move |
| 2 | ![#2](shots/shot_002_first.jpg) | 0:02.0 · 1.5s | set the scene: Pause on plain colour | An empty dark navy field fills the frame. Nothing moves. | — |
| 3 | ![#3](shots/shot_003_first.jpg) | 0:03.5 · 0.5s | add information: Show the reference pattern | Broadcast colour bars: seven tall bars above a thin strip an… | static |
| 4 | ![#4](shots/shot_004_first.jpg) | 0:04.0 · 0.4s | turn: Break the pattern with an organic shape | A Mandelbrot fractal with green and red lobes on a pink glow… | whole-frame zoom / pan |
| 5 | ![#5](shots/shot_005_first.jpg) | 0:04.4 · 0.6s | add information: Show the three primary colours | Three horizontal bands fade from black on the left to red, g… | static |
| 6 | ![#6](shots/shot_006_first.jpg) | 0:05.0 · 2.0s | set the mood: Rest on a warm colour | A plain warm gold field fills the frame. Nothing moves. | — |
| 7 | ![#7](shots/shot_007_first.jpg) | 0:07.0 · 0.8s | add information: Show brightness and colour ramps | Three stacked gradients: grey from black to white, olive to … | static |
| 8 | ![#8](shots/shot_008_first.jpg) | 0:07.8 · 2.2s | deliver the conclusion: Close on a counter | A test card: colour bars inside a large circle, a rainbow st… | static |

## Cast, scenes and props

- **Visual style**: flat generated test patterns

- No cast extracted this time (needs AI image reading)

## Sound

**Held tone**

- Not music: one held pitch (about 439 Hz), like a test tone, a beep or mains hum

<details class="ref"><summary>Sound measurements and evidence</summary>

![audio](audio.png)

- Loudness -21.1 dBFS, peak -16.3 dBFS
- sound runs across cuts, laid in post as one bed (background changes 0.2dB at cuts vs 0.2dB within shots)

</details>

## Open questions

- No AI listened to the soundtrack (the review covered the picture only): real voice versus TTS is inferred from the waveform; the effects were picked off the mix where the sound jumps, so plosives and drum hits can be counted too. Play the stems and each effect under “Sound” to check

## Appendix

### Shot by shot

Each shot has two parts: what is visible on screen, and how the tools infer it was made (with the basis); remake prompts last. Folded by default.

<details class="ref"><summary>#1 00:00.000–00:02.000 · code / template render</summary>

![shot_001](shots/shot_001.jpg)

**Visible on screen** (check against the frames)
- Picture: Full-frame colour bars in red, green, yellow, blue, magenta and cyan. A rainbow line sweeps down from the upper left while a small grey bar turns like a clock hand and a checkered patch stays put. Fixed frame.
- [AI assistant review] Flat colour bars with hard vertical edges and no texture
- [AI assistant review] The line and the grey bar move in exact steps

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 89%, 3D render 3%, 2D animation 2% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - The picture is procedural rainbow colour fields (fractal / shader) with almost no material texture (10% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 80% flat colour blocks, 95% of pixels use only 26 colours, 53% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: diagonal rainbow line sweeping across vertical colour bars, rotating grey bar, flat vector graphics, fixed camera

</details>

<details class="ref"><summary>#2 00:02.000–00:03.500 · code / template render</summary>

![shot_002](shots/shot_002.jpg)

**Visible on screen** (check against the frames)
- Picture: An empty dark navy field fills the frame. Nothing moves.
- [AI assistant review] One flat colour across the whole frame

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 97%, screen recording / screenshot 3%, 2D animation 0% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Picture is almost entirely still: 100% of adjacent frames are pixel-identical, first-to-last frame difference 0.00
  - The picture is large saturated colour fields with almost no material texture (0% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 100% flat colour blocks, 95% of pixels use only 1 colours, 0% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: plain dark navy background, nothing moves, fixed camera

</details>

<details class="ref"><summary>#3 00:03.500–00:04.000 · code / template render</summary>

![shot_003](shots/shot_003.jpg)

**Visible on screen** (check against the frames)
- Picture: Broadcast colour bars: seven tall bars above a thin strip and a row of black, white and dark blue blocks. Nothing moves.
- [AI assistant review] Hard-edged flat blocks, no noise

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 97%, screen recording / screenshot 3%, 2D animation 0% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Picture is almost entirely still: 100% of adjacent frames are pixel-identical, first-to-last frame difference 0.00
  - The picture is large saturated colour fields with almost no material texture (10% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 85% flat colour blocks, 95% of pixels use only 11 colours, 98% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: broadcast colour bars, flat graphics, fixed camera

</details>

<details class="ref"><summary>#4 00:04.000–00:04.400 · code / template render</summary>

![shot_004](shots/shot_004.jpg)

**Visible on screen** (check against the frames)
- Picture: A Mandelbrot fractal with green and red lobes on a pink glow. The view pushes in slowly toward the centre.
- [AI assistant review] Shader-style colour bands around the fractal edge

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 70%, still image + pan/zoom 16%, AI-generated video 6% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Whole frame moves as one rigid transform (100% inliers, 0.05px residual, no local motion) → pan/zoom on a still image: zoom +17.7%/s, pan 49px/s
  - Photographic texture: noise σ=0.24, 182 colours, 4% flat blocks

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: mandelbrot fractal on pink glow, slow push in, saturated colours

</details>

<details class="ref"><summary>#5 00:04.400–00:05.000 · code / template render</summary>

![shot_005](shots/shot_005.jpg)

**Visible on screen** (check against the frames)
- Picture: Three horizontal bands fade from black on the left to red, green and blue on the right. Nothing moves.
- [AI assistant review] Mathematically smooth gradients

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 96%, screen recording / screenshot 3%, static hold 1% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Picture is almost entirely still: 100% of adjacent frames are pixel-identical, first-to-last frame difference 0.00
  - The picture is large saturated colour fields with almost no material texture (4% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 67% flat colour blocks, 95% of pixels use only 44 colours, 100% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: three horizontal gradients from black to red, green and blue, fixed camera

</details>

<details class="ref"><summary>#6 00:05.000–00:07.000 · code / template render</summary>

![shot_006](shots/shot_006.jpg)

**Visible on screen** (check against the frames)
- Picture: A plain warm gold field fills the frame. Nothing moves.
- [AI assistant review] One flat colour across the whole frame

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 97%, screen recording / screenshot 3%, 2D animation 0% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Picture is almost entirely still: 100% of adjacent frames are pixel-identical, first-to-last frame difference 0.00
  - The picture is large saturated colour fields with almost no material texture (0% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 100% flat colour blocks, 95% of pixels use only 1 colours, 0% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: plain warm gold background, nothing moves, fixed camera

</details>

<details class="ref"><summary>#7 00:07.000–00:07.800 · code / template render</summary>

![shot_007](shots/shot_007.jpg)

**Visible on screen** (check against the frames)
- Picture: Three stacked gradients: grey from black to white, olive to violet, and green to pink. Nothing moves.
- [AI assistant review] Mathematically smooth gradients

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 96%, screen recording / screenshot 3%, static hold 1% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - Picture is almost entirely still: 100% of adjacent frames are pixel-identical, first-to-last frame difference 0.00
  - The picture is smooth colour gradients with almost no material texture (2% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 61% flat colour blocks, 95% of pixels use only 54 colours, 100% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: three stacked colour gradients, fixed camera

</details>

<details class="ref"><summary>#8 00:07.800–00:10.000 · code / template render</summary>

![shot_008](shots/shot_008.jpg)

**Visible on screen** (check against the frames)
- Picture: A test card: colour bars inside a large circle, a rainbow strip that slides sideways along the bottom, and a seconds counter on the right. Fixed frame.
- [AI assistant review] Segmented digits and flat bars, exact geometry

**How it was made, as inferred by the tools** (inferred, not seen)
- Inference: code / template render 86%, 3D render 4%, 2D animation 3% (fused_agent)
- Material: rendered by the creator
- Basis (tool measurements, not necessarily visible to the eye):
  - The picture is large saturated colour fields with almost no material texture (10% fine-texture pixels; footage, AI and 3D renders keep fabric / skin / noise texture): vector / gradient graphics drawn by code
  - Rendered texture: 76% flat colour blocks, 95% of pixels use only 57 colours, 80% axis-aligned edges

- Remake: Code render: have a strong coding model (such as Claude Opus 5.5 or later, or the Gemini 4 series) rebuild it in code from the rhythm, key frames and layout, optionally on an HTML video framework such as HyperFrames or Remotion; 100% controllable, no video model needed
  - Full video prompt: television test card with circle and sliding rainbow strip, seconds counter, fixed camera

</details>

### Metadata clues

- Encoder: `Lavf62.12.102`

### Notes

- Deterministic forensics is reliable on motion, whole-frame pan/zoom, rendered texture and 24→30 fps conversion; telling live action from AI from 3D needs image reading (a VLM or an AI assistant's review), and a look at the frames yourself.
- Platform transcoding usually strips metadata; missing metadata proves nothing.
- The full data is in `breakdown.json`; the package for models starts at `VIDEO.md`.

---

Made with [REA-VIDEO](https://github.com/JuneYaooo/rea-video) · https://github.com/JuneYaooo/rea-video
