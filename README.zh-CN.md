# shotnote

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md) | **简体中文**

把任意参考视频变成一份导演手法指南。

![慢放的咖啡水流切换到俯拍咖啡杯的定格画面](docs/demo/coffee.webp)

留意泡沫中的深色圆圈。镜头一切，咖啡杯就出现在同一个位置。这段画面节选自一支 10 秒的咖啡广告，shotnote 慢放了倒咖啡的过程，并在匹配剪辑的瞬间定格。

<sub>Mixkit · [倒咖啡](https://mixkit.co/free-stock-video/filling-a-white-cup-of-coffee-236/) · [咖啡杯](https://mixkit.co/free-stock-video/cup-of-coffee-on-top-of-coffee-beans-4992/)</sub>

<details>
<summary>用导出的提示词创作新场景</summary>

![原片、shotnote 慢放讲解和采用相同手法的新场景](docs/demo/shotnote.webp)

前 3 秒是原片。0:03 起，shotnote 慢放并讲解镜头。0:09 起，我们将提取的关键词用在月光下的森林场景中。两段视频均由我们用 FFmpeg 为 AI 生成的静态图片添加动效制成。

`slow zoom in, centered figure, strong backlight`

</details>

## 安装

```sh
npx skills add chamdom-ai/shotnote
```

[`skills`](https://github.com/vercel-labs/skills) 安装工具需要 Node.js 22.20 或更高版本。它会安装到当前项目，并询问要为哪些智能体配置。想自己选择的话：

| 用途 | 命令 |
| --- | --- |
| Claude Code | `npx skills add chamdom-ai/shotnote -a claude-code` |
| Codex | `npx skills add chamdom-ai/shotnote -a codex` |
| Cursor | `npx skills add chamdom-ai/shotnote -a cursor` |
| omp 以及其他读取 `.agents/skills/` 的智能体 | `npx skills add chamdom-ai/shotnote -a universal` |
| 同时安装到多个智能体 | `npx skills add chamdom-ai/shotnote -a claude-code -a codex` |
| 这台电脑上的所有项目 | 在 Claude Code、Codex 或 Cursor 的命令后加 `-g` |
| 不询问直接安装 | 加 `-y` |
| 用复制代替符号链接 | 加 `--copy` |

安装前想先看看，运行 `npx skills add chamdom-ai/shotnote --list`。不用 Node.js 安装的话，把 `skills/shotnote` 文件夹复制到你的智能体的技能文件夹里。如果智能体没有识别出新技能，重启智能体。

## 输出内容

shotnote 是一个 [Agent Skill](https://agentskills.io)。把视频交给你的编程智能体，它会把视频逐个镜头拆开，然后返回 `study.mp4`：同一段视频，但在需要时间的镜头处会暂停或进入慢动作。画面上叠加的文字（HUD）用通俗的话告诉你这个镜头用了什么导演手法，并在下方说明每种技法叫什么、这个名字是什么意思。

它面向没有学过电影的人：你喜欢某个视频的样子，想知道它在做什么，以及该怎么把它描述出来。

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

The camera looks up and creeps closer, so he seems to grow more dangerous with every step.
TERMS  Low Angle (camera looks up at the subject)  ·  Dolly-In (the whole camera moves closer)
```

同一个镜头在韩语指南中是这样的：

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.
용어  로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)  ·  달리 인(Dolly-In: 카메라가 직접 다가가는 움직임)
```

你还会得到一段以原速叠加同样 HUD 的视频、一份这个视频所用技法的术语表，以及每个镜头一条、可直接粘贴到 AI 视频模型里的提示词。

## 环境要求

| | 用途 |
| --- | --- |
| Python 3.10 或更高版本 | 所有功能。脚本只使用标准库 |
| `ffmpeg` 和 `ffprobe` | 所有功能 |
| 能打开图片的智能体 | 阅读镜头 |
| [`yt-dlp`](https://github.com/yt-dlp/yt-dlp)（可选） | 用视频 URL 代替本地文件 |
| [Pillow](https://python-pillow.org)（可选） | 当 ffmpeg 没有 libass 时，在 Windows 或 Linux 上绘制 HUD |

Homebrew 默认的 `ffmpeg` 编译时没有包含 libass（绘制字幕的库）。你不需要重新安装它。只要 shotnote 找到带 libass 的 ffmpeg（包括 Homebrew 单独提供的 `ffmpeg-full`），就会使用 libass。否则它会把 HUD 绘制成图片：在 macOS 上使用系统的文字引擎（无需安装任何东西），在其他系统上使用 Pillow（`python3 -m pip install pillow`）。遇到 libass 画不出来的内容（比如表情符号或可变字体）时，它也会自动切换到图片方式。

不需要 API 密钥或付费服务。脚本在你的电脑上运行，只有视频 URL 会让它们联网。不过你的智能体会查看视频的静止帧，所以这些帧会发送给它所用模型的提供方。

## 使用方法

这样向你的智能体提出请求：

```text
对 ~/Videos/perfume-ad.mp4 使用 shotnote
```

```text
用 shotnote 分析这个视频，并用简体中文解释：https://example.com/watch/123
```

```text
在 trailer.mp4 的 shotnote 指南里，让第 12 个镜头停在剑落下的那一帧，第 15 个镜头按原速播放。
```

```text
我已经用 reav 拆解过这个视频了，文件夹是 ./reav-out。用它生成 shotnote 指南。
```

### 你会得到什么

所有文件都放在 `shotnote-out/<name>/` 里：

| 文件 | 内容 |
| --- | --- |
| `study.mp4` | 指南本身。先看这个：它会在需要时间的镜头处暂停或放慢 |
| `annotated.mp4` | 以原速、原声叠加同样 HUD 的视频 |
| `glossary.md` | 这个视频用到的技法，每个技法都有解释，并列出使用它的镜头 |
| `prompts.md` | 每个镜头一条提示词，最后把整个序列整理成一份镜头清单 |
| `shots.json`、`keyframes/` | 检测到的镜头，每个镜头有一张静止图和一张由首帧、中间帧、末帧拼成的长条图 |
| `annotations.json` | 智能体写下的内容。见[修改指南](#修改指南) |

摘自一份 `glossary.md`：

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

在韩语指南中，同一个条目的标题是 `로우 앵글 (Low Angle)`，正文也是韩语。

摘自一份 `prompts.md`：

````markdown
## Shot 3 · 00:03.50 – 00:04.00 · 0.50s · Fast cut

**Tags:** Close-Up · Hard Cut

**Why it works:** A sudden close-up pulls the viewer in and raises the tension at once.

```text
close-up, hard cut, shallow depth of field, 85mm
```
````

### 输入：视频，或已有的分析结果

- **单独使用。** 从视频文件开始；如果装了 `yt-dlp`，也可以用 URL。shotnote 用 ffmpeg 找出剪辑点。
- **配合使用。** 从其他工具已经写出的文件夹开始，shotnote 会复用其中的镜头时间和备注。你不需要安装那个工具。

| 工具 | 传入的文件夹里有 |
| --- | --- |
| [reav](https://github.com/kunchenguid/reav) | `manifest.json`、`summary.md` 和 `measures/`；分析完成后还有 `board.json` |
| [rea-video](https://github.com/JuneYaooo/rea-video)，或其他按 [VIDEO.md 格式](https://github.com/videomd/videomd/blob/main/docs/spec.md)写出结果的工具 | `VIDEO.md`；如果来自 rea-video，还有 `breakdown.json` 和 `report.md` |

HUD 要叠加在源视频上，所以请准备好这个文件。shotnote 只在两种情况下会自己找到它：视频就在文件夹里（reav 会在文件夹里保留一份副本），或者 rea-video 是在这台电脑上分析的这个视频。其他情况下，你的智能体会向你要这个文件（自己运行脚本时用 `--video PATH`）。shotnote 不会仅仅因为文件夹里写了路径，就去打开别处的视频。

### 指南如何暂停和放慢

在 `study.mp4` 中，每个镜头会以三种方式之一播放。由你的智能体逐个镜头选择：

- **原样播放**，当镜头足够长，既能读完文字又能看清画面时。
- **定格**，用来看一张画面：构图、细节、姿势。镜头播放到中间帧，在那里带着 `FREEZE` 标记停住，直到你有足够时间读完文字，然后继续播放。如果另一帧更能说明要点（比如击中的那一刻），智能体会改为停在那一帧。定格期间没有声音，时长在 1.5 秒到 10 秒之间。
- **慢动作**，用来跟随移动的东西：镜头运动、快速动作、转场。整个镜头会放慢播放，默认是一半速度，并显示标明速度的标记：`0.5x SLOW`。声音也随之放慢，但音调不变。如果放慢后仍然太短、来不及读完，它还会再定格一次，定格的帧按同样方式选择。

如果智能体没有指定某个镜头的方式，就由规则决定：短于 1.2 秒的镜头，如果它的技法中有镜头运动就放慢，否则就定格；更长的镜头原样播放。

**预计 `study.mp4` 会比原视频长好几倍：** 对于每一两秒就切换一次的视频，大约是四倍，因为它会停下来让你阅读。说明和术语中每 30 个拉丁字母，或每 15 个韩文、日文或中文字符，会留出一秒。要改变节奏，渲染时加上 `--read-speed`：45 会停得短一些，20 会停得久一些。把 `annotations.json` 里的文字写短，也会让它变快。

`annotated.mp4` 从不停顿或放慢。HUD 和文档里的时间码是在原视频和 `annotated.mp4` 中的位置。在变长了的 `study.mp4` 里，请按镜头编号查找。

### 修改指南

向你的智能体提出请求，或者自己编辑 `annotations.json`，然后检查并重新渲染。以下字段决定你看到的内容：

| 字段 | 作用 |
| --- | --- |
| `explanation` | 关于这个镜头的那句话 |
| `tags` | 术语行里的两三个技法，用英文名称 |
| `study_mode` | `normal`、`freeze` 或 `slow` |
| `freeze_at` | 要停在的时刻，以原视频开头起算的秒数。省略时停在镜头中间 |
| `freeze_duration` | 定格或慢动作镜头停多少秒。省略时，停顿时长等于读完文字所需的时间 |
| `slow_factor` | 慢动作镜头的播放速度：`0.5` 是一半速度 |
| `glossary` | 每个技法一条，写在 `tags` 所用的名称下：该语言中的 `name`、给 HUD 用的简短 `meaning`，以及给 `glossary.md` 用的较长 `definition` |
| `prompt_keywords` | `prompts.md` 里的提示词。渲染时加 `--show-prompt`，也能在视频上看到 |

每个字段及其限制见[数据格式](skills/shotnote/references/data-formats.md)。

### 自己运行脚本

智能体负责的是查看镜头并写出 `annotations.json`。其余是五条命令，下面以在本仓库的克隆目录中运行为例：

```sh
# 1. 找出镜头
python3 skills/shotnote/scripts/extract_shots.py video.mp4 -o shotnote-out/video

# 2. 编写 shotnote-out/video/annotations.json（格式：skills/shotnote/references/data-formats.md）

# 3. 检查
python3 skills/shotnote/scripts/validate_annotations.py shotnote-out/video/annotations.json \
  --shots shotnote-out/video/shots.json

# 4. 先渲染 study.mp4，再渲染 annotated.mp4
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json --mode study
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json

# 5. 写出 glossary.md 和 prompts.md（它们会列出已渲染的视频名，所以放在最后）
python3 skills/shotnote/scripts/export_docs.py shotnote-out/video/annotations.json
```

全部选项：

| 脚本 | 选项 | 作用 |
| --- | --- | --- |
| `extract_shots.py` | `-o OUTDIR` | 结果输出位置。默认是 `shotnote-out/<name>/` |
| | `--threshold FLOAT` | 剪辑点检测灵敏度，默认 1.2。整个视频都漏掉剪辑点时试试 0.9，闪光或镜头晃动导致镜头被拆开时试试 2 |
| | `--min-shot SECONDS` | 更短的片段会并入相邻镜头。默认 0.2 |
| | `--add-cut SECONDS` | 在这个时间开始一个新镜头。可重复使用 |
| | `--remove-cut SECONDS` | 去掉离这个时间最近的剪辑点，距离最多 0.5 秒。可重复使用。每次运行都从检测到的剪辑点重新开始，所以要保留的修正每次都要重新指定 |
| | `--from {auto,video,reav,rea-video}` | 输入类型无法识别时，手动指定 |
| | `--video PATH` | 分析文件夹对应的源视频 |
| | `--keyframe-width PX` | 静止图的宽度。默认 640 |
| | `--no-strip` | 跳过首帧/中间帧/末帧的长条图 |
| | `--ffmpeg PATH` | 使用这个 ffmpeg |
| `validate_annotations.py` | `--shots SHOTS_JSON` | 同时检查标注是否与这些镜头一致 |
| | `--allow-partial` | 接受跳过了部分镜头的文件 |
| | `--taxonomy MD` | 用另一份术语列表检查标签 |
| | `--json` | 以 JSON 输出结果 |
| `render_overlay.py` | `-o OUT.mp4` | 更改结果的名称或位置 |
| | `--mode {overlay,study}` | `overlay` 写出 `annotated.mp4`，`study` 写出 `study.mp4`。默认是 `overlay` |
| | `--show-prompt` | 把提示词关键词加到 HUD 上。学习视频不会为它们延长停顿，所以如果也想读它们，请调低 `--read-speed` |
| | `--study-auto {motion,freeze,slow,off}` | `study` 模式如何处理没有 `study_mode` 的短镜头：镜头运动放慢、其余定格，全部定格，全部放慢，或不做处理。默认 `motion` |
| | `--fast-threshold SECONDS` | 短于这个时长的镜头算作短镜头。默认 1.2 |
| | `--read-speed COLUMNS` | 你每秒能读多少文字：默认 30 列，即 30 个拉丁字母或 15 个韩文、日文或中文字符。数值越小停得越久，每次最多 10 秒。设为 0 时，定格镜头停 `--freeze-duration` 的时长，慢动作镜头只有设了 `freeze_duration` 才会停 |
| | `--freeze-duration SECONDS` | 没有 `freeze_duration` 的定格镜头至少停多久。默认 1.5 |
| | `--slow-factor FACTOR` | 没有 `slow_factor` 的慢动作镜头的播放速度。默认 0.5；很短的镜头会更慢 |
| | `--font NAME_OR_PATH` | HUD 字体 |
| | `--taxonomy MD` | 从另一份列表中读取 HUD 上的简短含义，以及哪些术语属于镜头运动 |
| | `--renderer {auto,ass,coretext,pillow}` | 固定使用一种 HUD 绘制方式：libass、macOS 或 Pillow |
| | `--crf N` | 视频质量，默认 20。数值越低画质越好，文件越大 |
| | `--keep-hud DIR` | 把字幕文件或 HUD 图片保存到这里 |
| | `--ffmpeg PATH` | 使用这个 ffmpeg |
| `export_docs.py` | `-o OUTDIR` | 文档输出位置。默认在标注文件旁边 |
| | `--taxonomy MD` | 从另一份列表中读取术语和定义 |

把 `SHOTNOTE_FFMPEG` 设为一个路径，效果和 `--ffmpeg` 相同。要使用自己的术语列表，请把同一个文件通过 `--taxonomy` 传给接受这个选项的三个脚本。

## 语言和字体

指南会使用你指定的语言，或者你书写时用的语言；都无法确定时用英语。每种技法都会在本地名称旁边保留英文术语，因为教程和视频模型使用的就是英文术语：`로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)`。提示词关键词始终是英文。`glossary.md` 和 `prompts.md` 的标题和标签，在韩语指南中是韩语，在其他所有语言中都是英语。

### 输出语言

这份 README 也有 [English](README.md)、[한국어](README.ko.md) 和 [日本語](README.ja.md) 版本。指南本身可以用任何语言编写，脚本没有语言选项。语言由你的请求决定：

- **选择语言。** 智能体使用你指定的语言；没有指定时，使用你书写时用的语言；再无法确定时用英语。要指定语言，直接说出来即可，例如“用日语解释”或“用简体中文做指南”。
- **智能体写的内容。** 它用该语言写出每个镜头的 `explanation` 和 `glossary` 条目，并在 `annotations.json` 的 `language` 字段中用 BCP 47 标签（`en`、`ko`、`ja`、`zh-CN`）记录。默认是 `en`。要更改已完成指南的语言，让智能体重写这些文字和 `language`，然后重新检查、渲染和导出。
- **始终保持英文的内容。** `tags` 是标准英文术语，`prompt_keywords` 在任何语言中都是英文。HUD 上的 `SHOT`、`FREEZE`、`SLOW` 和 `PROMPT` 也始终是英文。
- **术语行。** 在非英语指南中，智能体会给每个标签写一条 `glossary` 条目，包含本地 `name` 和简短的 `meaning`。HUD 显示为 `名称(英文术语: 含义)`；没有本地名称时显示为 `英文术语 (含义)`。术语行前面的标签随语言变化：英语是 `TERMS`，韩语是 `용어`，日语是 `用語`，包括中文在内的其他语言都是 `TERMS`。
- **文档。** 当 `language` 是 `ko` 时，`glossary.md` 和 `prompts.md` 使用韩语标题和标签；其他语言都使用英语标题和标签。技法名称、写在 `glossary` 里的定义以及说明文字使用指南的语言。如果非英语指南缺少某个术语的条目，`glossary.md` 会改用术语表中的英文定义，并标明这是英文原文。`prompts.md` 末尾的镜头清单是提示词文本，所以在任何语言中都是英文。
- **字体。** shotnote 根据 `language` 和文字中的书写系统选择字体，如下表所示。如果已安装的字体都无法显示某个字符，渲染会指出是哪个字符，并以状态码 1 退出；请用 `--font` 指定一个包含该字符的字体后重新渲染。

shotnote 按顺序尝试下面这些字体，使用第一个已安装且包含文字中所有字符的字体；如果没有，就使用缺少字符最少的那个：

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| 韩语 | Pretendard, Pretendard Variable, Nanum Gothic, Apple SD Gothic Neo | Pretendard, Pretendard Variable, Malgun Gothic | Pretendard, Pretendard Variable, Noto Sans CJK KR, Noto Sans KR, NanumGothic |
| 日语 | Hiragino Sans, Hiragino Kaku Gothic ProN | Yu Gothic, Meiryo, MS Gothic | Noto Sans CJK JP, Noto Sans JP, IPAGothic, TakaoPGothic |
| 中文 | PingFang SC, Hiragino Sans GB, Heiti SC | Microsoft YaHei, SimHei | Noto Sans CJK SC, Noto Sans SC, WenQuanYi Zen Hei |
| 其他 | Helvetica Neue, Helvetica, Arial, Arial Unicode MS | Segoe UI, Arial, Nirmala UI, Leelawadee UI | Noto Sans, DejaVu Sans, Liberation Sans, Noto Sans CJK KR |

对于繁体中文（`zh-Hant`、`zh-TW`、`zh-HK`、`zh-MO`），如果这些字体有繁体版本，就使用繁体版本。在 Debian 或 Ubuntu 上，`sudo apt install fonts-noto-cjk` 会安装 Noto Sans CJK 字体。

要自己选择字体，传入已安装的字体名称或字体文件：`--font "Noto Sans CJK KR"` 或 `--font ~/fonts/MyFont.otf`。如果没有字体能显示某个字符，渲染会指出是哪个字符，并以状态码 1 退出。

## 工作原理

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

术语来自一份[摄影术语分类表](skills/shotnote/references/cinematography-taxonomy.md)，它为每个术语提供简短含义、通俗解释和对应的提示词关键词。两个 JSON 文件的规范见[数据格式](skills/shotnote/references/data-formats.md)。

## 局限

- **剪辑点检测会出错。** 它可能漏掉细微的剪辑点，也可能在闪光或镜头晃动处把一个镜头拆开。智能体会检查每个镜头的静止图；`--add-cut` 和 `--remove-cut` 用来修正单个边界，`--threshold` 用于整个视频都漏掉或误判剪辑点的情况。短的叠化和淡入淡出能被找到。长于约 1 秒的叠化在任何设置下通常都找不到，大多数划像、滑动和光圈转场也一样；这些地方请用 `--add-cut` 标出。
- **静止图无法证明镜头运动。** 智能体每个镜头只看几帧，看不到帧与帧之间的运动。推镜头和变焦看起来可能一样。
- **慢动作会重复帧。** shotnote 不会在帧之间生成新画面，所以播放越慢，画面越显得一帧一帧地跳动。
- **学习视频需要临时磁盘空间。** 渲染期间，它的声音以未压缩形式存储：一小时立体声大约 1.4 GB。结束后空间会释放。要使用其他磁盘，请设置 `TMPDIR`。
- **过长的术语行会被截断。** 当一个镜头的技法在说明下方放不下时，会先缩小显示，然后把最后几个从视频上省去。`glossary.md` 和 `prompts.md` 里仍然保留它们。
- **不分析声音。** 卡在节拍上的剪辑点不会被识别为这类剪辑点。
- **解读只是一种解读。** 它解释的是这个镜头可能带来的效果，而不是导演的本意。
- **提示词关键词描述的是一种观感。** 不同视频模型的结果会有差异，提示词里的镜头焦段是要达到的风格，而不是测量值。

## 合理使用

shotnote 用于分析和学习。请尊重版权和视频来源平台的条款，只下载你被允许下载的内容。两个视频都包含原始画面，所以未经许可不要转发他人视频的标注版本。学会技法，然后拍出属于你自己的画面。

## 仓库结构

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

`scripts/` 里的其他文件是这四个脚本共用的模块。

## 开发

```sh
python3 -m unittest discover -s tests -v                       # everything
python3 -m unittest discover -s tests -p 'test_study.py' -v    # one file
```

测试只需要 Python 和 ffmpeg。它们用 ffmpeg 的测试源生成示例视频。没安装 Pillow 时，Pillow 渲染器的测试会被跳过。

当你自己的 ffmpeg 没有 libass 时，要测试两种 HUD 绘制方式，就把带 libass 的构建放到 `.tools/ffmpeg/ffmpeg`，并在旁边放上 `ffprobe`。Git 会忽略这个文件夹，测试会自动找到它。设置 `SHOTNOTE_FFMPEG=/path/to/ffmpeg` 可以覆盖它。

要在智能体中试用你检出的代码，在另一个项目里运行 `npx skills add /path/to/shotnote`。

## 许可证

[MIT](LICENSE)
