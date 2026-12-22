---
videomd: 1
part: timeline
shots: 8
tokens: 754
---

# Timeline

One shot per line: `#<n> start-end (s) | key value | …`. A key ending in `~` is the tools' inference; keys without it are visible on screen or measured directly.
`story` job in the story and the point · `seen` what is on screen · `act` acting (emotion, strength, face) · `camera` camera move · `overlay` overlays · `made~` how it was made (inferred) · `material~` where the material came from (inferred) · `remake` remake route · `flag` needs a second look
Full detail for a shot is in `video/shots/<n>.md` (e.g. `video/shots/07.md`).

```videomd-timeline
#01 0.0-2.0 | story grab attention, Open on the busiest picture | seen Full-frame colour bars in red, green, yellow, blue, magenta … | camera smooth move | made~ code / template render 94% · runner-up 3D render 3% | material~ rendered by the creator | remake code render · Part 1
#02 2.0-3.5 | story set the scene, Pause on plain colour | seen An empty dark navy field fills the frame. Nothing moves. | camera — | made~ code / template render 97% · runner-up screen recording / screenshot 3% | material~ rendered by the creator | remake code render · Part 1
#03 3.5-4.0 | story add information, Show the reference pattern | seen Broadcast colour bars: seven tall bars above a thin strip an… | camera static | transition fade through 1.5s | made~ code / template render 97% · runner-up screen recording / screenshot 3% | material~ rendered by the creator | remake code render · Part 1
#04 4.0-4.4 | story turn, Break the pattern with an organic shape | seen A Mandelbrot fractal with green and red lobes on a pink glow… | camera whole-frame zoom / pan | made~ code / template render 72% · runner-up still image + pan/zoom 16% | material~ rendered by the creator | remake code render · Part 1
#05 4.4-5.0 | story add information, Show the three primary colours | seen Three horizontal bands fade from black on the left to red, g… | camera static | made~ code / template render 97% · runner-up screen recording / screenshot 3% | material~ rendered by the creator | remake code render · Part 1
#06 5.0-7.0 | story set the mood, Rest on a warm colour | seen A plain warm gold field fills the frame. Nothing moves. | camera — | made~ code / template render 97% · runner-up screen recording / screenshot 3% | material~ rendered by the creator | remake code render · Part 1
#07 7.0-7.8 | story add information, Show brightness and colour ramp… | seen Three stacked gradients: grey from black to white, olive to … | camera static | transition fade through 2.0s | made~ code / template render 96% · runner-up screen recording / screenshot 3% | material~ rendered by the creator | remake code render · Part 1
#08 7.8-10.0 | story deliver the conclusion, Close on a counter | seen A test card: colour bars inside a large circle, a rainbow st… | camera static | made~ code / template render 93% · runner-up 3D render 4% | material~ rendered by the creator | remake code render · Part 1
```
