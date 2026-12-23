# Cinematography taxonomy

The vocabulary for `tags` and `prompt_keywords` in `annotations.json`. Use the **Term** column as the tag, word for word. **Also called** lists names that mean exactly the same. **In short** says what the thing is; an English guide shows it on the video right after the term. **Plain explanation** is the longer text for `glossary.md`. **Prompt keywords** are phrases AI video models respond to.

Sections: Shot Size, Camera Angle, Composition, Camera Movement, Lens and Focus, Lighting, Color and Texture, Editing, Time and Speed.

### Choosing 2 or 3 tags

Under the explanation, the HUD shows a shot's tags in order as `name(Tag: meaning)`, or `Tag (meaning)` in English: `Low Angle (camera looks up at the subject)`. Usually only two fit comfortably; a line that is too long is drawn smaller, and loses terms from its end when that is not enough. So two tags is the normal number, the most telling one first. Add a third only when it really teaches something the other two do not.

1. Look at the shot's strip next to the strip before it. Ask: which choice, if it were undone, would change the feeling most? That is the first tag.
2. Add the next by the same test. Each tag answers a different question from the table below: `Low Angle`, `Dolly-In`, `Hard Cut`, not `Low Angle`, `Worm's-Eye View`, `Ground-Level Shot`. When two tags answer the same question, keep the more telling one.
3. Tag what is new. If ten shots in a row are warm and handheld, say so where it starts, then give the slots to what changes.
4. A tag for how the shot begins names the cut **into** it: compare the end frame of the previous strip with the start frame of this one. The first shot has no cut into it, so only `Fade In` fits there. `Fade to Black` and `Cut to Black` go on the shot that ends that way.
5. `Hard Cut` is how most shots begin. Use it when the cut itself does the work, or when nothing else is more telling.
6. `Rapid Cuts`, `Montage` and `Cross-Cutting` describe a run of shots. Tag them where the run starts.
7. Tag only what you can point to in the frames. Two certain tags beat three guesses.

| What a viewer would ask | Where the answer is |
| --- | --- |
| How big is the subject? | Shot Size |
| From where am I looking? | Camera Angle |
| How is the picture arranged? | Composition |
| How does the camera move? | Camera Movement |
| What does the lens do? | Lens and Focus |
| How is it lit? | Lighting, and `High Contrast` |
| What colors does it have? | The rest of Color and Texture |
| What was done or added to the picture? | `Split Screen`, `Double Exposure`, `Impact Frame`, `Film Grain`, `VHS Look`, `Atmospheric Haze`, `Cel Shading`, `Halftone Look`, `Effects Animation` |
| What am I meant to read? | `Text Overlay`, `Title Card` |
| How does the shot begin or end? | The rest of Editing |
| What part does the shot play? | `Reaction Shot`, `Insert Shot`, `Cutaway`, `Shot-Reverse-Shot`, `Flash Cut`, `Long Take`, `Rapid Cuts`, `Montage`, `Cross-Cutting` |
| How fast does it feel? | The rest of Time and Speed |

### A look the tables do not have

Use a listed term when one fits. When a look belongs to this one video, such as a street that turns into glowing outlines, make your own tag:

- One to three plain words in Title Case, with `Look` at the end for a style: `Wireframe Look`. Describe it, without the name of a film, brand or artist.
- Give it a `glossary` entry with a `meaning` in every language, English too: a few words on what it is, for the HUD. Without it the viewer sees a bare name. Add a `definition`, one sentence on what you see and then what you feel, when `glossary.md` should say more.
- Spell it the same way in every shot, and describe the look in `prompt_keywords`: `glowing wireframe outlines, see-through 3d buildings`.

Do the same for a standard film term that is missing here.

### Names and meanings in another language

When `language` is not `en`, give every tag you use an entry in `glossary`. The HUD puts its `name` and `meaning` around the English term: `역광(Backlight: 빛이 인물 뒤에서 비치는 조명)`.

- `name` is what people who make films and animation in that language really call it: a settled native word when there is one, else the usual spelling of the English word. Do not invent a translation. Leave `name` out when the language uses the English term as it is.
- `meaning` is a few plain words on what the thing **is**. What it does to the viewer belongs in `explanation`. No full stop, about 30 display columns or fewer (a Korean, Japanese or Chinese character counts as 2), never over 50.
- Do not explain one film word with another. Someone who has never held a camera should get it in a second.
- Terms that are easy to mix up must read differently: `Dolly-In` says the camera moves, `Zoom In` says it stays put.

| Tag | Language | `name` | `meaning` |
| --- | --- | --- | --- |
| `Low Angle` | Korean | 로우 앵글 | 카메라를 낮춰 올려다보는 구도 |
| `Dolly-In` | Korean | 달리 인 | 카메라가 직접 다가가는 움직임 |
| `Zoom In` | Korean | 줌 인 | 카메라는 그대로, 화면만 확대 |
| `Backlight` | Korean | 역광 | 빛이 인물 뒤에서 비치는 조명 |
| `Cross-Cutting` | Korean | 교차 편집 | 두 곳을 번갈아 보여 주는 편집 |
| `High Angle` | Japanese | 俯瞰 | 上から見下ろす構図 |
| `Dolly-In` | Japanese | ドリーイン | カメラごと近づく動き |

### Freeze or slow in a study video

`study.mp4` can hold one frame of a shot or slow the whole shot down. Either way it keeps the shot on screen until its text can be read, so a slowed shot is usually held on a frame too. Set `study_mode` on every shot, by what its first tag points to:

| What the first tag points to | `study_mode` |
| --- | --- |
| One still picture: a composition, a detail, a pose, a hit (`Symmetrical Composition`, `Insert Shot`, `Held Pose`, `Impact Frame`) | `freeze` |
| Something that moves or changes: a camera move, fast action, drawn motion, a transition (`Whip Pan`, `Match on Action`, `Smear Frame`, `Effects Animation`, `Morph Transition`) | `slow` |
| Anything, in a shot long enough to read the HUD and still watch the picture | `normal` |

Only a shot without a `study_mode` falls back to the automatic rule: under 1.2 s it is slowed when one of its tags is in the Camera Movement table (other than `Static Shot`) and held otherwise; a longer shot plays as it is.

- The frame that is held is `keyframes/shot_NNN.jpg`, the middle of the shot. Open it. If it misses the hit or the pose the sentence is about, set `freeze_at` to the moment that shows it. For motion, use `slow`, so the viewer sees the whole shot slowed before it stops.
- `Smear Frame`, `Effects Animation` and transitions are not camera movements, so the automatic rule holds a short shot of them. Write `slow`.
- Slowing changes speed and stretches sound. When the speed or the beat is the lesson (`Fast Motion`, `Speed Ramp`, `Beat Cut`), use `normal` if the shot can be read, else `freeze`.

### Directions and other variants

- Closer or farther, up or down: these feel different, so each direction is its own term. Tag the one you see: `Dolly-In` or `Dolly-Out`, `Zoom In` or `Zoom Out`, `Tilt Up` or `Tilt Down`, `Pedestal Up` or `Pedestal Down`, `Crane Up` or `Crane Down`.
- Left or right, clockwise or not: these feel alike, so `Pan`, `Truck`, `Orbit Shot` and `Camera Roll` have one term each. `Pan Left` or `Truck Right` is accepted as a tag and explained as `Pan` or `Truck`.
- The keywords in the tables leave out speed, and leave out direction where one term covers several. Put what you see in `prompt_keywords`: `slow pan left`, `crash zoom in on the eyes`, `rack focus from the hand to the face`, `speed ramp from fast to slow motion`, `animated on twos`.

### A scene change inside one unbroken camera move

Sometimes the camera never seems to stop, yet the place around it changes: it rolls through a corridor and comes out in another world. That stays one shot. The change is what a viewer remembers, so tag it, together with the move that carries it (`Camera Roll`, `Fly-Through`, `Dolly-In`):

- `Invisible Cut` when you cannot see the join, because darkness, blur, a passing object or the turn of the camera hides it.
- `Morph Transition` when you can watch one thing change shape and become the other.
- Not `Match Cut`: that is a cut you can see, between two shots.

This tag may stand beside one for the cut into the shot, since they name two different moments.

Name both places and the move in `prompt_keywords`: `camera rolls through a wooden corridor that becomes a red void, seamless transition, one continuous shot`.

### Reading camera movement from a strip

A strip shows the start, middle and end of one shot. Pick one near object and one far object and follow both across the three frames.

| What changes from start to end | Tag |
| --- | --- |
| Subject and background both grow, and the near object grows faster than the far one | `Dolly-In` (shrinking: `Dolly-Out`) |
| Everything grows in the same proportion, as if the first frame had been cropped | `Zoom In` (reversed: `Zoom Out`) |
| Only the subject grows and the background is unchanged | The subject walked closer: `Static Shot` |
| The subject keeps its size while the background stretches or shrinks behind it | `Dolly Zoom` |
| The view shifts sideways and near and far objects shift together | `Pan` |
| The view shifts sideways and near objects slide past far ones | `Truck` |
| The view shifts up or down from one spot, and upright lines start to lean | `Tilt Up`, `Tilt Down` |
| The view rises or sinks and near objects slide past far ones | `Pedestal Up`, `Pedestal Down`; if the change in height is large, `Crane Up`, `Crane Down` |
| The edges of a door, gap or crowd grow past the frame and a new space opens behind them | `Fly-Through` |
| A moving subject keeps its size and place while the background slides past at different speeds | `Tracking Shot` (background shifts as one flat piece: `Pan`) |
| You see a new side of the subject and the background sweeps behind it | `Orbit Shot` (background unchanged: the subject turned) |
| The horizon turns from frame to frame | `Camera Roll` (tilted equally in all three: `Dutch Angle`) |
| Framing is identical and sharpness moves from one object to another | `Rack Focus` |
| Framing is identical and only the subject changes | `Static Shot` |

Three stills cannot settle these:

- **Sound**: `J-Cut`, `L-Cut`, `Beat Cut`. Use them only when the user, a transcript or the shot's `hints` tell you what is heard.
- **Speed**: `Slow Motion`, `Fast Motion`, `Speed Ramp`, `Reverse Motion`, `Stepped Animation`, and `Freeze Frame` or `Held Pose` versus a subject that just happens to be still.
- **Smoothness**: `Handheld Shot` versus `Steadicam Shot`. Three frames show where the camera went, not how it shook.
- **Anything between the samples**: a `Whip Pan`, a `Crash Zoom`, a `Camera Shake`, an `Impact Frame`, a `Smear Frame`, a `Flash Cut`, a short `Dissolve`, a move that goes out and comes back.

When speed, smoothness or a move between the samples would be the most telling tag, look at more frames before using it. This makes one sheet of 8 frames from the second that starts at 12.0:

```sh
ffmpeg -y -ss 12.0 -t 1 -i VIDEO -vf "fps=8,scale=320:-2,tile=4x2" -frames:v 1 OUT/keyframes/check.jpg
```

An `Impact Frame`, a `Smear Frame` or a `Flash Cut` can fall between those 8 frames, and `Stepped Animation` shows only when you compare neighbors. For these, look at every frame: use `-vf "scale=240:-2,tile=8x4"` and start just before the moment.

If you still cannot tell, tag something you can see.

### Writing `prompt_keywords`

Take one or two phrases from the row of each tag, add what else is clearly visible, and put them in this order:

1. shot size and angle
2. camera movement, with its speed and direction
3. lighting
4. lens and focus
5. color and mood

`low-angle medium shot, slow dolly-in, golden hour rim light, 35mm lens, shallow depth of field, warm color palette, tense mood`

- Leave the subject out or keep it generic (`lone figure`, `product`), without names or brands. The reader adds a subject of their own.
- Ask for one camera move per shot. Several at once often blur into an aimless drift.
- Replace the example objects and colors in a row with the ones in the shot.
- For animation, begin with how it is drawn (`2d anime, clean line art, flat cel shading`), and leave out lens and film-stock words unless the drawing imitates a camera.
- Say what should be there, not what should not: `smooth, stable camera`, not `no shaking`.
- Leave cuts out unless the cut is the point of the shot. The prompt is for this one shot.
- Aim for 150 characters at most.

## Shot Size

Judge by where the picture cuts off the body: head to toe, knees, waist, chest, face.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Extreme Wide Shot | EWS, Extreme Long Shot, ELS | huge place, tiny people | The place is huge and people are tiny or hard to spot, which makes the world feel vast and a person feel alone. | `extreme wide shot, tiny figure in a vast landscape, epic scale` |
| Establishing Shot | | first view of the whole place | A view of the whole place before anything happens, so you know where you are and settle into the scene. | `wide establishing shot, entire location in view` |
| Wide Shot | WS, Long Shot, LS | whole person plus the place around | Shows the whole person with plenty of the place around them, so you understand who is where and what is going on. | `wide shot, full body visible, surrounding environment in view` |
| Full Shot | FS, Full Body Shot, Full-Length Shot, Head-to-Toe Shot | one person from head to toe | The person fills the picture from head to toe, so you enjoy the pose, the clothes and every dance move. | `full shot, head to toe, full body in frame` |
| Medium Wide Shot | MWS, Medium Long Shot, MLS, Medium Full Shot, Cowboy Shot, American Shot, Knee Shot | person from the knees or thighs up | Shows a person from the knees or thighs up, near enough to read the face but with room for bold gestures and action. | `medium wide shot, body visible from the knees or thighs up` |
| Medium Shot | MS, Mid Shot, Waist Shot | person from the waist up | Shows a person from the waist up, about as near as someone you are chatting with, so it feels natural. | `medium shot, framed from the waist up` |
| Medium Close-Up | MCU, Bust Shot, Chest Shot | person from the chest up | Shows the head and chest, so you follow the face closely but still keep a comfortable distance. | `medium close-up, framed from the chest up` |
| Close-Up | CU, Tight Shot, Big Close-Up, BCU | a face or object fills the picture | A face or an object fills the picture, so small feelings and details become the whole story. | `close-up, subject fills the frame` |
| Extreme Close-Up | ECU, XCU | one small detail fills the picture | Only one small part fills the picture, such as an eye or a fingertip, which feels intense or very private. | `extreme close-up, a single detail fills the frame` |
| Macro Shot | Macro, Macro Close-Up, Macro Lens | a tiny thing shown huge | Something tiny, such as a water drop or a thread, looks giant, so ordinary things feel new and precious. | `macro shot, macro lens, fine surface texture` |
| Two-Shot | 2-Shot, Two-Person Shot | two people in one picture | Two people share the picture, so the space between them shows you how they feel about each other. | `two-shot, two people in the same frame` |

## Camera Angle

`High Angle` looks down at a slant. `Overhead Shot` and `Bird's-Eye View` look straight down, the first from just above, the second from high in the sky. `Aerial Shot` is any view from the sky, whatever the slant.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Eye-Level Shot | Eye Level, Eye-Level Angle, Neutral Angle | camera as high as the person's eyes | The camera is as high as the person's eyes, so you feel like an equal standing right there. | `eye-level shot, neutral angle` |
| Low Angle | Low-Angle Shot, Upward Angle | camera looks up at the subject | The camera looks up from below, so the person or thing seems big, strong or a little scary. | `low-angle shot, camera looking up at the subject` |
| High Angle | High-Angle Shot, Downward Angle | camera looks down at the subject | The camera looks down from above, so the person seems small, weak or lost. | `high-angle shot, camera looking down at the subject` |
| Overhead Shot | Top-Down Shot, Top-Down View, Top Shot, God's-Eye View | looking straight down from just above | The camera points straight down from just above, so a table, busy hands or dancers become a neat, pleasing pattern. | `overhead shot, top-down view, camera pointing straight down` |
| Bird's-Eye View | Bird's-Eye, Bird's-Eye Shot | looking straight down from the sky | You look straight down from very high, so streets and people turn into a map and you feel far above it all. | `bird's-eye view from high above, map-like perspective` |
| Aerial Shot | Aerial View, Drone Shot | filmed from the air, as by a drone | Filmed from the sky by a drone or aircraft, it shows how big the land is and feels free and grand. | `aerial drone shot, flying high above the scene` |
| Worm's-Eye View | Worm's-Eye, Worm's-Eye Shot, Extreme Low Angle | looking straight up from the ground | The camera is at the very bottom looking almost straight up, so trees and towers rise over you like giants. | `worm's-eye view, looking straight up from the ground` |
| Ground-Level Shot | Ground Level, Floor-Level Shot | camera on the ground, looking ahead | The camera sits on the ground and looks ahead, so feet, wheels and grass feel close and exciting. | `ground-level shot, camera resting on the ground` |
| Dutch Angle | Dutch Tilt, Canted Angle, Oblique Angle, Tilted Horizon | picture tilted to one side | The picture is tilted so the ground is not level, which makes the scene feel wrong, tense or dizzy. | `dutch angle, tilted horizon, canted angle` |
| Over-the-Shoulder Shot | OTS, Over-the-Shoulder, Over-Shoulder Shot | looking past someone's shoulder | You look past one person's shoulder at someone else, so you feel part of their conversation. | `over-the-shoulder shot, shoulder in the soft foreground` |
| Point-of-View Shot | POV, POV Shot, Point of View, First-Person Shot, First-Person View, Subjective Shot | seen through a character's eyes | You see exactly what a character sees, so it feels as if everything is happening to you. | `pov shot, first-person perspective` |
| Profile Shot | Side Profile, Profile View, Side View | subject seen exactly from the side | Shows a face or object exactly from the side, so you notice its outline and the person can seem distant or thoughtful. | `side profile shot, subject facing sideways` |
| Shot From Behind | From Behind, Rear Shot, Rear View, Back View | person seen from the back | You see a person's back as they look ahead, so you wonder what they feel and look where they are looking. | `shot from behind, subject facing away from the camera` |
| Selfie Shot | Selfie, Selfie Angle, Selfie Video, Arm's-Length Shot | person films themselves at arm's length | The person films themselves at arm's length, so it feels like a casual video from a friend. | `selfie shot, filmed at arm's length, handheld phone camera` |

## Composition

- `Hero Shot` shows off whoever or whatever the scene is about. `Product Shot` is for something that is for sale.
- `Foreshortening` makes the one part that comes at the camera huge. `Wide-Angle Lens` stretches the whole picture.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Rule of Thirds | Thirds | subject a third in from the edge | The main thing sits about a third of the way in from the edge, not in the middle, which looks relaxed and balanced. | `rule of thirds composition, subject off-center` |
| Centered Framing | Center Framing, Centered Composition, Center Composition, Centered Shot | subject in the middle of the picture | The main thing is right in the middle, so your eyes go there at once and it feels important or formal. | `centered composition, subject in the middle of the frame` |
| Symmetrical Composition | Symmetry, Symmetrical Framing, Symmetrical Shot | left and right halves match | The left and right halves look like mirror images, which feels neat, calm or strangely perfect. | `symmetrical composition, balanced left and right` |
| Leading Lines | Leading Line | lines that point to the subject | Roads, rails or walls form lines that pull your eyes to the main thing, so it feels like the place to be. | `leading lines converging on the subject` |
| Frame Within a Frame | Frame Within Frame, Frame in Frame, Natural Framing | a door or window frames the subject | A door, window or arch makes a second border around the person, so they look trapped or you feel you are peeking in. | `frame within a frame, subject framed by a doorway or window` |
| Negative Space | Empty Space, Copy Space, Minimalist Framing | mostly empty picture, small subject | Most of the picture is left empty around a small subject, which feels lonely or calm and leaves room for words. | `negative space, minimalist composition, small subject against an empty background` |
| Foreground Framing | Foreground Blur, Shoot-Through, Shooting Through | seen past something blurry up close | Something blurry near the camera, such as leaves or glass, covers part of the view, so you feel you are secretly watching. | `shot through blurred foreground elements, sense of depth` |
| Layered Composition | Layered Depth, Deep Staging | things near, midway and far away | Things are placed near, in the middle and far away, so the flat screen feels like a deep place you could walk into. | `layered composition, distinct foreground, midground and background` |
| Reflection Shot | Reflection, Mirror Shot, Mirror Reflection | subject seen as a reflection | You see someone in a mirror, window or puddle, which hints at a hidden side of them. | `reflection shot, subject seen as a reflection in glass or water` |
| Direct Address | Direct-to-Camera, To-Camera, Talking to Camera, Look to Camera, Fourth Wall Break | person looks straight at the camera | The person looks straight at the camera, and may even talk to you, so it feels personal and hard to ignore. | `subject looking directly into the camera, eye contact with the viewer` |
| Hero Shot | | the star shown big and at its best | The star of the scene, a person or a thing, is shown big and at its very best, so you admire it. | `hero shot, subject dominates the frame, dramatic lighting` |
| Product Shot | Product Hero Shot, Pack Shot | a thing for sale, shown on its own | Something for sale is shown alone, clean and well lit, so you notice every detail and start to want it. | `product shot, isolated product, clean background, premium commercial look` |
| Foreshortening | Extreme Foreshortening, Foreshortened Pose | a fist or foot coming at you looks huge | A fist, foot or blade coming at you looks huge while the body behind it looks small, so it seems to burst out of the screen. | `extreme foreshortening, exaggerated perspective, limb thrust toward the camera` |

## Camera Movement

- `Dolly-In` moves the camera. `Zoom In` only enlarges the picture.
- `Pan`, `Tilt Up` and `Tilt Down` turn the camera on the spot. `Truck`, `Pedestal Up` and `Pedestal Down` carry it sideways, up or down.
- `Crane Up` and `Crane Down` cover a large height. `Crane Shot` is for a sweep that goes across or changes direction.
- `Tracking Shot` keeps up with something that moves. `Truck` needs no moving subject.
- `Handheld Shot` wobbles all the time. `Camera Shake` is one jolt at a blow or a blast.
- `Fly-Through` passes through an opening or a scene. `FPV Drone Shot` dives and banks like a racing drone.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Static Shot | Static Camera, Locked-Off Shot, Locked-Off, Fixed Shot, Fixed Camera, Tripod Shot | camera does not move | The camera does not move at all, so you watch what happens inside the picture and feel calm, or tense as you wait. | `static shot, locked-off camera, camera remains completely still` |
| Dolly-In | Push-In, Track-In, Dolly Forward | the whole camera moves closer | The whole camera moves closer, so you feel drawn toward the person as the moment gets more important. | `dolly-in, camera pushes in toward the subject` |
| Dolly-Out | Pull-Out, Pull-Back, Track-Out, Dolly Back, Dolly Backward | the whole camera moves away | The whole camera backs away, so the person shrinks and the place opens up, which feels lonely or like a goodbye. | `dolly-out, camera pulls back from the subject` |
| Zoom In | | picture enlarges, camera stays put | The camera stays put and the picture is enlarged, so everything grows equally, as if you were starting to stare. | `zoom in, camera position fixed` |
| Zoom Out | | view widens, camera stays put | The camera stays put and the view gets wider, so you find out what is around the subject. | `zoom out, camera position fixed, surroundings come into view` |
| Crash Zoom | Snap Zoom, Quick Zoom, Fast Zoom, Whip Zoom | sudden, very fast zoom | The picture jumps closer or farther away in a split second, which feels funny, shocking or like a sudden gasp. | `crash zoom, sudden extremely fast zoom` |
| Dolly Zoom | Vertigo Effect, Vertigo Shot, Zolly | only the background grows or shrinks | The person stays the same size while the background stretches or shrinks, as if the floor were dropping away in shock. | `dolly zoom, vertigo effect, background perspective shifts behind the subject` |
| Pan | Pan Left, Pan Right, Panning Shot, Camera Pan | camera turns left or right in place | The camera stays in one spot and turns left or right, like turning your head to explore a place. | `camera pan, camera rotates horizontally from a fixed position` |
| Whip Pan | Swish Pan, Zip Pan, Whip Pan Transition | camera turns so fast the view smears | The camera turns so fast that the picture smears, which gives a jolt of energy or hides the jump to the next shot. | `fast whip pan, motion blur` |
| Tilt Up | | camera turns upward in place | The camera stays in one spot and looks higher and higher, so something tall appears bit by bit and feels huge. | `tilt up, camera rotates upward from a fixed position` |
| Tilt Down | | camera turns downward in place | The camera stays in one spot and looks lower and lower, so you find out what is waiting below. | `tilt down, camera rotates downward from a fixed position` |
| Truck | Truck Left, Truck Right, Trucking Shot, Crab Shot | the whole camera slides sideways | The whole camera slides sideways, so near things pass faster than far ones, like the view from a train window. | `camera trucks sideways, smooth lateral movement, parallax` |
| Pedestal Up | | camera rides up like an elevator | The whole camera rises while looking straight ahead, like an elevator going up, so you see over what was in the way. | `pedestal up, camera rises vertically, level view` |
| Pedestal Down | | camera rides down like an elevator | The whole camera sinks while looking straight ahead, like an elevator going down, so you arrive at someone's level. | `pedestal down, camera lowers vertically, level view` |
| Crane Up | Boom Up, Jib Up | camera rises high into the air | The camera rises high into the air, so people shrink and the place spreads out, which feels grand or like an ending. | `crane up, camera rises high above the scene` |
| Crane Down | Boom Down, Jib Down | camera comes down from high above | The camera sinks from high in the air toward the people below, so you land in the middle of their story. | `crane down, camera descends from high above into the scene` |
| Crane Shot | Crane, Jib Shot, Boom Shot | camera swings through air on a long arm | The camera swings through the air on a long arm, up, down or across, which makes a moment feel grand. | `crane shot, camera sweeps through the air` |
| Tracking Shot | Follow Shot, Following Shot, Leading Shot | camera travels along with the subject | The camera travels behind, beside or ahead of someone or something that moves, so you feel you are going along. | `tracking shot, camera moves with the subject at matching speed` |
| Orbit Shot | Orbit, Orbit Left, Orbit Right, Arc Shot, Arc, Circling Shot, 360 Shot, 360-Degree Shot | camera curves around the subject | The camera curves around someone or something, partway or in a full circle, so you see new sides and it feels special. | `camera orbits around the subject, curved camera path` |
| Handheld Shot | Handheld, Handheld Camera, Shaky Cam | held by hand, so the picture wobbles | The picture wobbles because someone is holding the camera, so it feels real, rushed or nervous, as if you were there. | `handheld camera, natural shake, documentary feel` |
| Camera Shake | Screen Shake, Impact Shake | picture jolts at a hit or a blast | The whole picture jolts for a moment, as if the blow or blast had hit the camera too, so you feel how strong it was. | `camera shake on impact, one sudden jolt` |
| Steadicam Shot | Steadicam, Gimbal Shot, Gimbal, Stabilized Shot | camera glides without any shaking | The camera glides smoothly through a place without any shaking, so you seem to float along as in a dream. | `steadicam shot, smooth gliding camera, stabilized movement` |
| Camera Roll | Roll, Roll Left, Roll Right, Barrel Roll | picture turns like a steering wheel | The picture turns like a steering wheel, so up and down get mixed up and you feel dizzy or weightless. | `camera roll, rotating horizon` |
| Fly-Through | Fly-Through Shot, Camera Fly-Through | camera flies through a gap or a scene | The camera flies through a door, a gap or a whole scene into the space beyond, so you feel pulled into that world. | `camera flies through the scene, continuous forward fly-through` |
| FPV Drone Shot | FPV, FPV Shot, FPV Drone | view from a small, fast, diving drone | A small, fast drone dives through gaps and around corners, so it feels like riding a roller coaster. | `fpv drone shot, fast agile flight, camera weaves through the space` |
| Reveal Shot | Reveal, Camera Reveal | camera moves to show something hidden | The camera moves until something hidden comes into view, which surprises you or answers a question. | `reveal shot, camera moves until the hidden subject comes into view` |

## Lens and Focus

`Shallow Depth of Field` keeps the subject sharp and blurs the rest. `Soft Focus` makes the whole picture hazy. `Bokeh` is the look of blurred lights.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Shallow Depth of Field | Shallow Focus, Shallow DOF, Blurred Background, Background Blur | subject sharp, background blurry | Only the subject is sharp and the rest is blurry, so you forget everything else and feel close to it. | `shallow depth of field, softly blurred background` |
| Deep Focus | Deep Depth of Field, Deep DOF | near and far are both sharp | Everything from near to far is sharp, so you can explore the whole picture and choose what to watch. | `deep focus, foreground and background both sharp` |
| Rack Focus | Focus Pull, Pull Focus, Focus Shift | focus shifts from one thing to another | One thing turns blurry as another turns sharp, so your attention is led to what matters now. | `rack focus, focus shifts from one subject to another` |
| Soft Focus | Dreamy Glow | whole picture hazy and glowing | The whole picture is a little hazy and glowing, which feels like a dream, a memory or a love story. | `soft focus, dreamy glow, diffused highlights` |
| Bokeh | Bokeh Lights, Bokeh Balls | blurred lights turned into soft dots | Lights far behind the subject melt into soft round blobs, which makes a night scene feel magical or romantic. | `soft bokeh, background lights blurred into circles` |
| Wide-Angle Lens | Wide-Angle, Wide-Angle Shot, Wide Lens | wide view that stretches near things | Fits a lot into the picture and stretches what is near, so rooms look bigger and close things look bold. | `wide-angle lens, 24mm, exaggerated perspective` |
| Telephoto Lens | Telephoto, Telephoto Shot, Long Lens, Lens Compression, Compressed Perspective | shot from afar, background looks close | Filmed from far away, so the background looks big and near, which feels crowded or as if someone is being watched. | `telephoto lens, 85mm, compressed perspective` |
| Fisheye Lens | Fisheye, Fisheye Shot | picture bulges like a bubble | The picture bulges like a round bubble, which feels playful, wild or like looking through a peephole. | `fisheye lens, extreme barrel distortion` |
| Anamorphic Look | Anamorphic, Anamorphic Lens, Anamorphic Widescreen | very wide picture with light streaks | A very wide picture with long streaks of light and oval blurs, which feels like a big movie in a theater. | `anamorphic lens, widescreen, horizontal lens flares` |
| Lens Flare | Flare | glow or streaks from a bright light | Bright light hits the camera and leaves glowing spots or streaks, which feels warm, dreamy or futuristic. | `cinematic lens flare, glowing spots and streaks of light` |
| Tilt-Shift | Tilt-Shift Lens, Tilt-Shift Effect, Miniature Effect, Miniature Look | real place blurred to look like a toy | A real place is blurred above and below, so it looks like a tiny toy model and feels cute and playful. | `tilt-shift lens, miniature effect, narrow band of focus` |

## Lighting

- Hard or soft: look at the edge of the shadows, not at the brightness. A sharp edge is `Hard Light`, a blurry edge is `Soft Light`.
- High-key or low-key: look at how much of the picture is dark.
- Light from behind: a thin bright edge on a subject whose front is still lit is `Rim Light`, a glow around a darker subject is `Backlight`, a solid black shape is `Silhouette`.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| High-Key Lighting | High Key, High-Key Light, Bright and Airy | bright all over, hardly any shadows | Everything is bright with almost no dark shadows, which feels cheerful, clean and safe. | `high-key lighting, bright and even, minimal shadows` |
| Low-Key Lighting | Low Key, Low-Key Light, Chiaroscuro, Film Noir Lighting, Noir Lighting | mostly dark, only a few parts lit | Most of the picture is dark and only a few parts are lit, which feels mysterious, serious or dangerous. | `low-key lighting, deep shadows, dramatic contrast` |
| Hard Light | Hard Lighting, Harsh Light, Hard Shadows | light that makes sharp-edged shadows | Strong, direct light makes dark shadows with sharp edges, which feels tough, dramatic or hot. | `hard directional light, sharp-edged shadows` |
| Soft Light | Soft Lighting, Diffused Light, Soft Diffused Light | light that makes soft, faint shadows | The light is spread out, so shadows are faint with blurry edges, which feels gentle, calm and kind to faces. | `soft diffused light, gentle shadows` |
| Natural Light | Natural Lighting, Available Light, Daylight | only light from the sun or sky | Only the sun or sky lights the scene, outdoors or through a window, so it feels honest and like real life. | `natural light, realistic daylight` |
| Three-Point Lighting | 3-Point Lighting | lit by three lamps around the subject | A main lamp, a weaker one and one from behind light the subject, so it looks clear and polished, like a TV interview. | `three-point lighting, key light, fill light and rim light` |
| Rim Light | Rim Lighting, Rim-Lit, Edge Light, Edge Lighting | thin bright line around the subject | A light from behind draws a thin bright line around the person, so they stand out from the dark and look heroic. | `rim light, glowing edge around the subject, dark background` |
| Backlight | Backlighting, Backlit, Backlit Shot, Contre-Jour | main light is behind the subject | The main light shines from behind the subject toward you, so the edges glow and it feels dreamy or mysterious. | `backlit subject, strong light from behind, glowing edges` |
| Silhouette | Silhouette Shot, Silhouetted | black shape against something bright | The person is a black shape against something bright, so you see only the outline and it feels mysterious or epic. | `silhouette against a bright background, strong backlighting` |
| Side Light | Side Lighting, Side-Lit, Split Lighting | light comes from one side | Light comes from one side, so half the face is bright and half is dark, which hints at a secret or an inner fight. | `dramatic side lighting, half of the face in shadow` |
| Top Light | Top Lighting, Overhead Light, Overhead Lighting | light falls from straight above | Light falls straight down, so the eyes sink into shadow and a person looks lonely, tired or threatening. | `overhead lighting, light falling from directly above` |
| Underlighting | Underlight, Uplighting, Lit From Below | light comes from below | Light comes from below, like a flashlight under your chin, so shadows go the wrong way and it feels spooky. | `underlighting, face lit from below, eerie shadows` |
| Rembrandt Lighting | Rembrandt, Rembrandt Light | dark cheek with a triangle of light | One side of the face is dark except for a small triangle of light on the cheek, which feels serious, like an old painting. | `rembrandt lighting, triangle of light on the shadowed cheek` |
| Beauty Lighting | Butterfly Lighting, Glamour Lighting | soft front light, almost no shadows | Soft light from the front smooths the skin and leaves almost no shadows, so a face looks flawless and glamorous. | `soft beauty lighting, butterfly lighting, luminous skin` |
| Golden Hour | Golden Hour Light, Magic Hour, Sunset Light, Sunrise Light | low golden sun near sunrise or sunset | Near sunrise or sunset the sun is low and golden, which makes everything feel warm, romantic or hopeful. | `golden hour, warm low sunlight, long shadows` |
| Blue Hour | Twilight, Dusk, Dusk Light | blue light before sunrise, after sunset | Just before sunrise or after sunset the light is deep blue, which feels quiet, cool and a little sad. | `blue hour, twilight, cool blue ambient light` |
| Neon Lighting | Neon, Neon Light, Neon Lights, Neon Glow | lit by glowing, colorful signs | Glowing pink, blue or green signs color the scene, which feels like a big city at night, exciting and a bit lonely. | `neon lighting, glowing neon signs, colorful glow on the scene` |
| Gel Lighting | Colored Gel Lighting, Color Gels, Colored Light, Colored Lighting | colored lamps tint the subject | Colored lamps turn people red, blue or purple, which sets a strong mood at once, as in many music videos. | `colored gel lighting, saturated colored light on the subject` |
| Practical Lighting | Practicals, Practical Light, Practical Lights | light from lamps you see in the scene | The light seems to come from things you can see, such as lamps, candles or screens, so the place feels real and cozy. | `practical lights, visible light sources in the scene` |
| Volumetric Light | Volumetric Lighting, God Rays, Light Rays, Light Shafts, Light Beams, Sunbeams | visible beams of light in the air | You can see beams of light cutting through dust, smoke or fog, which feels magical, holy or dramatic. | `volumetric lighting, visible light rays through haze` |
| Dappled Light | Leaf Shadows, Patterned Shadows, Gobo Lighting | patches of shadow from leaves or blinds | Shadows of leaves, blinds or shapes fall across the subject, which feels summery or full of secrets. | `dappled light, patterned shadows across the subject` |
| Spotlight | Spotlit, Single Spotlight | one beam lights only the subject | One strong beam lights only the subject and the rest stays dark, so you cannot look anywhere else. | `single spotlight on the subject, dark surroundings` |
| Strobe Light | Strobe, Strobe Lighting, Flashing Lights | light flashing very fast | The light flashes on and off very fast, so movements look chopped up and it feels wild, like a party or a nightmare. | `strobe lighting, rapidly flashing light` |

## Color and Texture

- `Golden Hour` and `Neon Lighting` name a light you can see in the scene. Use the terms here when the whole picture has been given a color or a surface.
- One bright color in a plain picture is `Accent Color`. Two colors set against each other are `Color Contrast`; if they are blue-green shadows and orange skin or lights, `Teal and Orange`.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Warm Palette | Warm Tones, Warm Colors, Warm Grade | mostly yellow, orange and red | The picture is mostly yellow, orange and red, which feels cozy, happy or like a fond memory. | `warm color palette, amber and golden tones` |
| Cool Palette | Cool Tones, Cool Colors, Cool Grade, Cold Tones | mostly blue and green | The picture is mostly blue and green, which feels calm, lonely, cold or high-tech. | `cool color palette, blue tones` |
| Teal and Orange | Orange and Teal, Teal & Orange, Teal-Orange Grade | blue-green shadows, orange skin | Shadows are blue-green while skin and lights are orange, so people pop out and it feels like a big action movie. | `teal and orange color grade, cinematic color grading` |
| Monochromatic Palette | Monochrome Palette, Single-Color Palette | shades of a single color | Nearly everything is a shade of one color, which looks stylish and spreads one mood over the whole scene. | `monochromatic color palette, shades of a single color` |
| Black and White | Black & White, B&W, Monochrome, Grayscale | no color, only black, gray and white | There is no color, only black, gray and white, so you notice light and faces and it feels timeless or serious. | `black and white, monochrome` |
| Muted Colors | Muted Palette, Desaturated, Desaturated Colors, Faded Colors, Washed-Out Colors | weak, grayish colors | The colors are weak and grayish, which feels quiet, sad, old or true to life. | `muted color palette, desaturated tones` |
| Vibrant Colors | Vibrant Palette, Vivid Colors, Saturated Colors, High Saturation, Bold Colors | strong, bright colors | The colors are strong and bright, which feels fun, loud and full of energy. | `vibrant saturated colors, bold color palette` |
| Pastel Palette | Pastels, Pastel Colors, Pastel Tones | pale, milky colors | The colors are pale and milky, such as baby pink and mint, which feels sweet, soft and dreamy. | `soft pastel color palette` |
| Color Contrast | Contrasting Colors | two very different colors together | Two very different colors face each other, such as gold against blue, so you see two sides at once and feel them clash. | `strong color contrast, two opposing colors in the frame` |
| Accent Color | Color Pop, Pop of Color | one bright color in a plain picture | One bright color stands out in a plain scene, like a red coat in the snow, so it feels important at once. | `single bold accent color against a neutral background` |
| High Contrast | High-Contrast Look, Punchy Contrast | very bright brights, very dark darks | Bright parts are very bright and dark parts are very dark, which feels bold and dramatic. | `high contrast, deep blacks, bright highlights` |
| Film Grain | Grain, Grainy Film | fine specks, as on old film | Fine, dancing specks cover the picture as on old film, which makes it feel handmade, real or like a memory. | `film grain, shot on 35mm film` |
| VHS Look | VHS, VHS Effect | fuzzy, like an old video tape | The picture is fuzzy with smeared colors and wobbly lines, like an old home-video tape, which feels nostalgic or creepy. | `vhs tape look, analog video noise, retro camcorder footage` |
| Atmospheric Haze | Haze, Fog, Mist | thin fog or smoke in the air | Thin fog or smoke hangs in the air, so far things fade away and the place feels deep, mysterious or dreamy. | `atmospheric haze, thin fog hanging in the air` |
| Cel Shading | Cel-Shaded, Cel-Shaded Look, Toon Shading | flat colors with hard-edged shadows | Flat colors and shadows with hard edges, as in a TV anime, so the picture looks clean, bold and drawn. | `cel-shaded animation, flat colors, hard-edged shadows, clean line art` |
| Halftone Look | Halftone, Halftone Dots | shading made of small printed dots | Shadows and colors are made of small dots, as in a printed comic book, which feels loud, playful and retro. | `halftone dot shading, comic book print texture` |
| Effects Animation | FX Animation | animated fire, water, smoke or energy | Fire, smoke, water or bolts of energy are drawn as moving shapes, so the power in the scene looks huge and alive. | `hand-drawn effects animation, stylized fire, smoke and energy bursts` |

## Editing

- Same view, later in time: `Jump Cut`. Same moment, tighter view: `Punch-In`. Different scenes, same shape or movement: `Match Cut`. One movement seen from two sides: `Match on Action`.
- `Insert Shot` shows a detail inside the scene. `Cutaway` leaves the scene to show something else.
- `J-Cut`: the new sound comes first. `L-Cut`: the old sound stays on.
- `Push-In` is a camera move (`Dolly-In`). `Punch-In` is a cut.
- What flashes? Plain white between two shots: `Flash Transition`. A different picture for a few frames: `Flash Cut`. The same picture turned black, white or inverted at a blow: `Impact Frame`.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Hard Cut | Cut, Straight Cut, Clean Cut | one shot switches straight to another | One shot is replaced by the next in an instant, the plainest way to move on, so the story feels quick and clear. | `hard cut to the next shot` |
| Jump Cut | Jump Cuts, Jump-Cut Sequence | same view skips ahead in time | The same view skips ahead in time, so the person seems to pop into a new position, which feels fast and restless. | `jump cut, same framing, subject jumps forward in time` |
| Match Cut | Graphic Match, Shape Match | cut linking two similar shapes or moves | A cut joins two different scenes by a similar shape or movement, so your mind links them and it feels clever. | `match cut, matching shape and position between shots` |
| Match on Action | Cut on Action, Cutting on Action, Action Cut | cut in the middle of a movement | The cut comes in the middle of a movement that goes on in the next shot, so it feels smooth and you hardly notice it. | `cut on action, movement continues across the cut` |
| Smash Cut | | sudden cut between two opposites | A sudden cut between opposites, such as calm to chaos or loud to silent, made to shock you or make you laugh. | `smash cut, abrupt jump between opposite moods` |
| J-Cut | Pre-Lap | next scene's sound comes in early | You hear the next scene before you see it, so you get curious and slide into it. | `j-cut, audio from the next scene starts before the picture changes` |
| L-Cut | | earlier scene's sound carries on | The picture changes but you still hear the scene before, so its words or mood stay with you. | `l-cut, audio from the previous scene continues over the new shot` |
| Cross-Cutting | Cross-Cut, Intercutting, Parallel Editing, Parallel Action | back and forth between two places | The video keeps switching between two places where things happen at the same time, so you worry how it will end. | `cross-cutting between two scenes happening at the same time` |
| Shot-Reverse-Shot | Shot-Countershot | back and forth between two people | The view switches back and forth between two people facing each other, so you follow both sides and feel for both. | `shot-reverse-shot, alternating angles between two people facing each other` |
| Reaction Shot | Reaction, Reaction Cut | a face responding to what happened | Shows someone's face just after something happens, so you feel it along with them. | `reaction shot, close-up of the face responding` |
| Cutaway | Cutaway Shot | brief look at something else | The video leaves the main action for a moment to show something related, which adds meaning or lets you breathe. | `cutaway shot of a related detail nearby` |
| Insert Shot | Insert, Detail Shot, Cut-In | close view of one detail in the scene | A close view of one thing inside the scene, such as a key or a phone screen, so you feel that it matters. | `insert shot, close-up detail of an object` |
| Punch-In | Punch-In Cut | cut to a closer view, same direction | A cut to a closer view from the same direction, which feels like someone raising their voice on an important word. | `cut to a tighter framing from the same angle` |
| Dissolve | Cross Dissolve, Crossfade, Lap Dissolve | one picture melts into the next | One picture slowly melts into the next, which feels like time passing, a memory or a dream. | `cross dissolve, one scene slowly melts into the next` |
| Fade In | Fade From Black, Fade Up | picture appears out of black | The picture slowly appears out of darkness, which feels like opening your eyes at the start of a story. | `fade in from black` |
| Fade to Black | Fade Out | picture slowly goes dark | The picture slowly goes dark, like a curtain closing, so you feel that something has ended. | `slow fade to black` |
| Cut to Black | Smash to Black | screen turns black in an instant | The screen turns black in an instant, which leaves you hanging and makes the next sound or title hit harder. | `sudden cut to black` |
| Flash Cut | Flash Insert, Subliminal Cut | another image for a split second | A different picture appears for only a few frames and is gone, like a thought you cannot stop, so you feel it more than see it. | `flash cut, split-second glimpse of another image` |
| Flash Transition | White Flash | white flash between two shots | The screen blinks white between two shots, like a camera flash, which feels like a hit, a shock or a sudden memory. | `white flash transition between shots` |
| Wipe | Wipe Transition, Screen Wipe | new picture sweeps over the old one | An edge sweeps across the screen and leaves the new picture behind it, which feels playful, like turning a page. | `wipe transition, new scene sweeps across the screen` |
| Invisible Cut | Hidden Cut, Masked Cut, Seamless Cut, Seamless Transition | a cut you are not meant to notice | One view becomes another and the join is hidden by darkness, blur or something passing by, so it feels like one unbroken ride. | `seamless transition, one scene flows into the next in one continuous camera move` |
| Morph Transition | Morph, Morphing | one thing changes into another | One thing changes shape and becomes another right before your eyes, which feels magical or strange. | `seamless morph transition, subject transforms into another shape` |
| Long Take | One-Take, One-Shot, Oner, Single Take, Continuous Shot, Continuous Take | one long shot without a cut | The camera keeps filming for a long time without a cut, so it feels real and you hold your breath. | `one continuous shot, long take, uninterrupted action` |
| Montage | Montage Sequence | many short shots sum up one idea | Many short shots together show a lot of time or one big idea quickly, so you feel the change or the excitement grow. | `montage, series of short shots` |
| Rapid Cuts | Rapid Cutting, Fast Cuts, Fast Cutting, Quick Cuts, Quick Cutting, Fast-Paced Editing | new shot every second or faster | The shots change about every second or faster, so your heart beats quicker and you feel excited or overwhelmed. | `rapid cuts, fast-paced editing` |
| Beat Cut | Beat-Synced Cut, Beat Sync, Cut on the Beat, Cut to the Beat, Music-Synced Cut | cut lands on the beat of the music | The shot changes exactly on a beat of the music, so picture and sound feel like one dance. | `cuts synced to the beat of the music` |
| Split Screen | Split-Screen Effect, Multi-Panel, Side-by-Side | screen divided into several pictures | The screen is divided into parts that show different things at once, so you compare them or feel how much is going on. | `split screen, two scenes side by side` |
| Double Exposure | Multiple Exposure, Superimposition | two pictures laid over each other | Two pictures lie on top of each other, such as a forest inside a face, which feels like seeing a thought or a dream. | `double exposure, two images blended together` |
| Text Overlay | On-Screen Text, Super | words on top of the picture | Words appear on the screen, so you get the message even without sound and it feels loud and clear. | `bold on-screen text, clean typography` |
| Title Card | Intertitle | a screen with only a title or text | The screen shows only a title or a few words, so you stop and read, and what comes next feels important. | `title card, bold lettering on a plain background` |

## Time and Speed

- What smears? The whole picture: `Whip Pan`. A soft blur on whatever moves: `Motion Blur`. A figure drawn stretched for a frame or two: `Smear Frame`. Streaks drawn around something: `Speed Lines`.
- What stops? Everything: `Freeze Frame`. Only the figure, while the camera, hair or smoke may go on: `Held Pose`.

| Term | Also called | In short | Plain explanation | Prompt keywords |
| --- | --- | --- | --- | --- |
| Slow Motion | Slow-Mo, Slo-Mo | everything slower than real life | Everything moves slower than in real life, so you notice every detail and the moment feels important or beautiful. | `slow motion, fluid movement` |
| Fast Motion | Sped-Up Footage, Speed-Up, Fast Forward, Undercranking | everything faster than real life | Everything moves faster than in real life, which feels funny, busy or rushed. | `fast motion, sped-up movement` |
| Speed Ramp | Speed Ramping | speed changes within one shot | The speed changes within one shot, such as fast and then suddenly slow, so the key moment hits harder. | `speed ramp, speed changes suddenly within the shot` |
| Time-Lapse | | hours or days shown in seconds | Hours or days rush by in seconds, so clouds race, shadows crawl and you feel time flying. | `time-lapse, hours passing in seconds` |
| Freeze Frame | Freeze, Frozen Frame, Still Frame | the whole picture stops like a photo | The movement suddenly stops like a photo, so the moment feels important and you have time to take it in. | `freeze frame, all motion stops` |
| Reverse Motion | Reverse, Reverse Playback, Reversed Footage, Rewind | action plays backward | The action plays backward, so spilled milk jumps back into the glass, which feels magical or strange. | `reverse motion, action playing backward` |
| Bullet Time | Time Slice | time stops while the camera moves | Time almost stops while the camera moves around the action, so you feel as if you had superpowers. | `bullet time, action frozen in mid-air, camera orbits the subject` |
| Motion Blur | Blurred Motion | moving things smear into streaks | Moving things leave smeared streaks behind them, so you can feel how fast they are. | `motion blur, streaking movement, sense of speed` |
| Impact Frame | Hit Frame | split-second color flip at a hit | At the moment of a blow, the picture flips to black, white or strange colors for a frame or two, so you feel the hit. | `impact frame, high-contrast black-and-white flash at the moment of the hit` |
| Smear Frame | Smear, Animation Smear | fast body drawn as a stretched streak | For a frame or two, a fast arm or body is drawn stretched into a streak, so the move feels quick and springy. | `smear frame, fast limbs stretched into drawn streaks, 2d animation` |
| Speed Lines | Motion Lines, Action Lines | drawn streaks that show speed | Streaks are drawn around or behind something fast, as in a comic book, so you feel the rush. | `anime speed lines, drawn streaks of motion` |
| Held Pose | Hold, Held Drawing, Held Frame | figure holds still for a moment | The figure stops dead in a strong pose for a beat, so you take it in and feel the next move coming. | `held pose, figure holds completely still for a beat` |
| Stepped Animation | On Twos, On Threes, Animated on Twos, Animated on Threes | each drawing stays for 2 or 3 frames | Each drawing stays for two or three frames before the next, so movement looks crisp and hand-drawn, not silky. | `stepped animation, each drawing held for two or three frames` |
| Stop Motion | Stop-Motion Animation | toys or clay moved photo by photo | Toys or clay are moved a little between photos, so they seem alive in a jerky, handmade and charming way. | `stop-motion animation, handcrafted look` |
| Seamless Loop | Loop, Perfect Loop, Infinite Loop, Looping Shot | end flows back into the start | The end joins the beginning perfectly, so the clip never seems to stop and you keep watching. | `seamless loop, last frame matches the first frame` |
