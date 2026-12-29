# shotnote

[English](README.md) | [한국어](README.ko.md) | **日本語** | [简体中文](README.zh-CN.md)

参考動画を演出ガイドに変えます。

![コーヒーを注ぐスロー映像から真上のカップの静止画に切り替わる場面](docs/demo/coffee.webp)

泡の中の黒い円に注目してください。カットが変わると、同じ位置にカップが現れます。10秒のコーヒー広告から、shotnote が注ぐ様子をスロー再生し、マッチカットの瞬間で止める部分を抜き出しました。

<sub>Mixkit · [注ぐ場面](https://mixkit.co/free-stock-video/filling-a-white-cup-of-coffee-236/) · [カップ](https://mixkit.co/free-stock-video/cup-of-coffee-on-top-of-coffee-beans-4992/)</sub>

<details>
<summary>書き出したプロンプトのキーワードを別のシーンに応用する</summary>

![元の映像、shotnote のスロー解説、同じ技法を使った別のシーン](docs/demo/shotnote.webp)

最初の3秒は元の映像です。0:03からは shotnote がスロー再生しながら演出を解説します。0:09からは、抽出したキーワードを月明かりの森のシーンに応用しました。どちらも AI で生成した静止画に FFmpeg で動きを加えたものです。

`slow zoom in, centered figure, strong backlight`

</details>

## インストール

```sh
npx skills add chamdom-ai/shotnote
```

[`skills`](https://github.com/vercel-labs/skills) インストーラーには Node.js 22.20 以降が必要です。現在のプロジェクトにインストールし、どのエージェントに設定するかを尋ねます。自分で選ぶ場合は次のようにします。

| 対象 | コマンド |
| --- | --- |
| Claude Code | `npx skills add chamdom-ai/shotnote -a claude-code` |
| Codex | `npx skills add chamdom-ai/shotnote -a codex` |
| Cursor | `npx skills add chamdom-ai/shotnote -a cursor` |
| omp など `.agents/skills/` を読むエージェント | `npx skills add chamdom-ai/shotnote -a universal` |
| 複数のエージェントをまとめて | `npx skills add chamdom-ai/shotnote -a claude-code -a codex` |
| このコンピューターのすべてのプロジェクト | Claude Code、Codex、Cursor のコマンドに `-g` を追加 |
| 質問なしでインストール | `-y` を追加 |
| シンボリックリンクではなくコピー | `--copy` を追加 |

インストール前に中身を見るには `npx skills add chamdom-ai/shotnote --list` を実行します。Node.js なしでインストールするには、`skills/shotnote` フォルダーをエージェントのスキルフォルダーにコピーします。エージェントが新しいスキルを認識しない場合は、エージェントを再起動してください。

## 出力内容

shotnote は [Agent Skill](https://agentskills.io) です。コーディングエージェントに動画を渡すと、動画をショットごとに分解し、`study.mp4` を返します。`study.mp4` は同じ動画ですが、時間が必要なショットでは一時停止するかスローモーションになります。映像の上に重ねられる文字（HUD）が、そのショットにどんな演出が使われているかをやさしい言葉で伝え、その下に各技法の呼び名と、その名前の意味を示します。

映画を学んだことがない人のためのツールです。ある動画の見た目が好きで、その動画が何をしているのか、そしてそれをどう指示すればよいのかを知りたいときに使います。

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

The camera looks up and creeps closer, so he seems to grow more dangerous with every step.
TERMS  Low Angle (camera looks up at the subject)  ·  Dolly-In (the whole camera moves closer)
```

同じショットを韓国語のガイドで見るとこうなります。

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.
용어  로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)  ·  달리 인(Dolly-In: 카메라가 직접 다가가는 움직임)
```

このほかに、同じ HUD を元の速度で重ねた動画、この動画が使っている技法の用語集、AI 動画モデルにそのまま貼り付けられるショットごとのプロンプトも得られます。

## 必要なもの

| | 用途 |
| --- | --- |
| Python 3.10 以降 | すべての機能。スクリプトは標準ライブラリだけを使います |
| `ffmpeg` と `ffprobe` | すべての機能 |
| 画像を開けるエージェント | ショットの読み取り |
| [`yt-dlp`](https://github.com/yt-dlp/yt-dlp)（任意） | ローカルファイルの代わりに動画 URL を使う |
| [Pillow](https://python-pillow.org)（任意） | ffmpeg に libass がないとき、Windows や Linux で HUD を描く |

Homebrew の標準の `ffmpeg` は、字幕を描くライブラリである libass なしでビルドされています。入れ直す必要はありません。shotnote は、Homebrew の別パッケージである `ffmpeg-full` を含め、libass を持つ ffmpeg が見つかればそれを使います。見つからなければ HUD を画像として描きます。macOS ではシステムの文字描画エンジンを使うのでインストールするものはなく、それ以外では Pillow（`python3 -m pip install pillow`）を使います。絵文字や可変フォントなど、libass が描けないものがあるときも、自動的に画像方式に切り替わります。

API キーや有料サービスは必要ありません。スクリプトは手元のコンピューターで動き、ネットワークを使うのは動画 URL を渡したときだけです。ただしエージェントは動画の静止フレームを見るので、そのフレームはエージェントが使うモデルの提供元に送られます。

## 使い方

エージェントに次のように頼みます。

```text
~/Videos/perfume-ad.mp4 に shotnote を使って
```

```text
この動画を shotnote で分析して、日本語で説明して: https://example.com/watch/123
```

```text
trailer.mp4 の shotnote ガイドで、ショット 12 は剣が当たるフレームで止めて、ショット 15 は通常の速度で再生して。
```

```text
この動画はもう reav で分析済みで、フォルダーは ./reav-out です。これで shotnote のガイドを作って。
```

### 得られるもの

すべてのファイルは `shotnote-out/<name>/` に作られます。

| ファイル | 内容 |
| --- | --- |
| `study.mp4` | ガイド本体。まずこれを見ます。時間が必要なところで一時停止したり、遅くなったりします |
| `annotated.mp4` | 同じ HUD を、元の速度と元の音声のまま重ねた動画 |
| `glossary.md` | この動画が使っている技法。技法ごとに説明と、その技法が使われているショットの一覧が付きます |
| `prompts.md` | ショットごとのプロンプトと、シーケンス全体を 1 つのショットリストにまとめたもの |
| `shots.json`、`keyframes/` | 検出されたショット。ショットごとに静止画 1 枚と、最初・中間・最後のフレームを並べたストリップがあります |
| `annotations.json` | エージェントが書いた内容。[ガイドを変える](#ガイドを変える)を参照してください |

`glossary.md` の 1 項目:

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

韓国語のガイドでは、同じ項目の見出しが `로우 앵글 (Low Angle)` になり、本文も韓国語になります。

`prompts.md` の 1 項目:

````markdown
## Shot 3 · 00:03.50 – 00:04.00 · 0.50s · Fast cut

**Tags:** Close-Up · Hard Cut

**Why it works:** A sudden close-up pulls the viewer in and raises the tension at once.

```text
close-up, hard cut, shallow depth of field, 85mm
```
````

### 入力: 動画、またはすでにある分析結果

- **単独で使う。** 動画ファイルから始めます。`yt-dlp` があれば URL でも構いません。カットは shotnote が ffmpeg で見つけます。
- **連携して使う。** 別のツールがすでに書き出したフォルダーから始めると、shotnote はそのショットの時間とメモを再利用します。そのツールがインストールされている必要はありません。

| ツール | 渡すフォルダーに入っているもの |
| --- | --- |
| [reav](https://github.com/kunchenguid/reav) | `manifest.json`、`summary.md`、`measures/`。読み取りが完了していれば `board.json` も |
| [rea-video](https://github.com/JuneYaooo/rea-video)、または [VIDEO.md 形式](https://github.com/videomd/videomd/blob/main/docs/spec.md)で書き出す他のツール | `VIDEO.md`。rea-video なら `breakdown.json` と `report.md` も |

HUD は元の動画の上に重ねるので、そのファイルを手元に用意してください。shotnote が元の動画を自分で見つけるのは 2 つの場合だけです。動画がフォルダーの中にある場合（reav はコピーをフォルダーに置きます）と、rea-video がこのコンピューターでその動画を分析した場合です。それ以外では、エージェントがファイルを尋ねます（スクリプトを自分で実行する場合は `--video PATH`）。フォルダーにパスが書かれているという理由だけで、別の場所にある動画を開くことはありません。

### ガイドが止まり、遅くなる仕組み

`study.mp4` では、各ショットは次の 3 つのいずれかで再生されます。ショットごとにエージェントが選びます。

- **そのまま再生。** 文字を読みながら映像も見られるくらいショットが長いとき。
- **フリーズ。** 構図、細部、ポーズなど、1 枚の絵を見るとき。ショットは中間フレームまで再生され、そこで `FREEZE` バッジとともに文字を読む時間だけ止まり、そのあと再生が続きます。打撃の瞬間のように別のフレームのほうが要点をよく示す場合は、エージェントがそこで止めます。止まっている間は無音で、止まる時間は 1.5 秒から 10 秒です。
- **スローモーション。** カメラの動き、速いアクション、トランジションなど、動くものを追うとき。ショット全体が遅く、既定では半分の速度で再生され、`0.5x SLOW` のように速度を示すバッジが付きます。音声も一緒に遅くなりますが、音の高さは変わりません。遅くしても読むには短すぎる場合は、同じ方法で選んだフレームでさらに止まります。

エージェントがショットの扱いを決めなかった場合は、規則が決めます。1.2 秒未満のショットは、技法のどれかがカメラの動きなら遅くなり、そうでなければ止まります。それより長いショットはそのまま再生されます。

**`study.mp4` は元の動画の数倍の長さになると考えてください。** 1〜2 秒ごとにカットが変わる動画では、読むために止まるので約 4 倍になります。説明と用語に含まれるラテン文字 30 文字、または韓国語・日本語・中国語の文字 15 文字ごとに 1 秒を取ります。ペースを変えるには `--read-speed` を付けてレンダリングします。45 なら止まる時間が短く、20 なら長くなります。`annotations.json` の文章を短くしても速くなります。

`annotated.mp4` は止まったり遅くなったりしません。HUD とドキュメントに出るタイムコードは、元の動画と `annotated.mp4` での位置です。長くなる `study.mp4` では、ショット番号で探してください。

### ガイドを変える

エージェントに頼むか、`annotations.json` を自分で編集し、チェックしてからもう一度レンダリングします。見え方は次のフィールドで決まります。

| フィールド | 役割 |
| --- | --- |
| `explanation` | ショットについての 1 文 |
| `tags` | 用語の行に出る技法 2〜3 個。英語名で書きます |
| `study_mode` | `normal`、`freeze`、`slow` のいずれか |
| `freeze_at` | 止める瞬間。元の動画の先頭からの秒数。省くとショットの中間で止まります |
| `freeze_duration` | フリーズまたはスローのショットが何秒止まるか。省くと、文字を読むのにかかる時間だけ止まります |
| `slow_factor` | スローのショットの再生速度。`0.5` は半分の速度 |
| `glossary` | `tags` で使った名前ごとに 1 つ置く項目。その言語での `name`、HUD 用の短い `meaning`、`glossary.md` 用の長い `definition` |
| `prompt_keywords` | `prompts.md` に入るプロンプト。`--show-prompt` を付けてレンダリングすると動画にも表示されます |

すべてのフィールドとその制限は[データ形式](skills/shotnote/references/data-formats.md)にあります。

### スクリプトを自分で実行する

エージェントの担当は、ショットを見て `annotations.json` を書くことです。残りは 5 つのコマンドです。ここでは、このリポジトリをクローンした場所で実行する例を示します。

```sh
# 1. ショットを見つける
python3 skills/shotnote/scripts/extract_shots.py video.mp4 -o shotnote-out/video

# 2. shotnote-out/video/annotations.json を書く（形式: skills/shotnote/references/data-formats.md）

# 3. チェックする
python3 skills/shotnote/scripts/validate_annotations.py shotnote-out/video/annotations.json \
  --shots shotnote-out/video/shots.json

# 4. study.mp4、続いて annotated.mp4 をレンダリングする
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json --mode study
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json

# 5. glossary.md と prompts.md を書く（レンダリングした動画の名前を載せるので最後に）
python3 skills/shotnote/scripts/export_docs.py shotnote-out/video/annotations.json
```

すべてのオプション:

| スクリプト | オプション | 効果 |
| --- | --- | --- |
| `extract_shots.py` | `-o OUTDIR` | 結果の出力先。既定は `shotnote-out/<name>/` |
| | `--threshold FLOAT` | カット検出の感度。既定は 1.2。動画全体でカットを見逃すときは 0.9、フラッシュやカメラの揺れでショットが分割されるときは 2 を試してください |
| | `--min-shot SECONDS` | これより短い断片は隣のショットにまとめます。既定は 0.2 |
| | `--add-cut SECONDS` | この時刻から新しいショットを始めます。繰り返し指定できます |
| | `--remove-cut SECONDS` | この時刻に最も近いカットを取り除きます。距離は最大 0.5 秒。繰り返し指定できます。実行のたびに検出されたカットからやり直すので、残したい修正はそのたびに指定してください |
| | `--from {auto,video,reav,rea-video}` | 入力の種類が認識されないときに指定します |
| | `--video PATH` | 分析フォルダーに使う元の動画 |
| | `--keyframe-width PX` | 静止画の幅。既定は 640 |
| | `--no-strip` | 最初・中間・最後のストリップを省きます |
| | `--ffmpeg PATH` | この ffmpeg を使います |
| `validate_annotations.py` | `--shots SHOTS_JSON` | 注釈がこのショット一覧と一致するかもチェックします |
| | `--allow-partial` | 一部のショットを飛ばしたファイルも受け付けます |
| | `--taxonomy MD` | 別の用語リストでタグをチェックします |
| | `--json` | 結果を JSON で出力します |
| `render_overlay.py` | `-o OUT.mp4` | 結果の名前や場所を変えます |
| | `--mode {overlay,study}` | `overlay` は `annotated.mp4`、`study` は `study.mp4` を書き出します。既定は `overlay` |
| | `--show-prompt` | プロンプトのキーワードを HUD に追加します。学習用動画はそれを読む時間を延ばさないので、一緒に読みたい場合は `--read-speed` を下げてください |
| | `--study-auto {motion,freeze,slow,off}` | `study_mode` のない短いショットを `study` モードがどう扱うか。カメラの動きは遅くして残りは止める、すべて止める、すべて遅くする、何もしない。既定は `motion` |
| | `--fast-threshold SECONDS` | これより短いショットを短いショットとみなします。既定は 1.2 |
| | `--read-speed COLUMNS` | 1 秒に読む文字の量。既定は 30 カラム、つまりラテン文字 30 文字、または韓国語・日本語・中国語の文字 15 文字。小さくするほど止まる時間が長くなり、1 回あたり最大 10 秒です。0 にすると、フリーズのショットは `--freeze-duration` の時間だけ止まり、スローのショットは `freeze_duration` があるときだけ止まります |
| | `--freeze-duration SECONDS` | `freeze_duration` のないフリーズのショットが最低限止まる時間。既定は 1.5 |
| | `--slow-factor FACTOR` | `slow_factor` のないスローのショットの再生速度。既定は 0.5。とても短いショットはさらに遅くなります |
| | `--font NAME_OR_PATH` | HUD のフォント |
| | `--taxonomy MD` | HUD の短い意味と、どの用語がカメラの動きかを別のリストから取ります |
| | `--renderer {auto,ass,coretext,pillow}` | HUD を描く方法を 1 つに固定します: libass、macOS、Pillow |
| | `--crf N` | 動画の品質。既定は 20。小さいほど高画質で、ファイルは大きくなります |
| | `--keep-hud DIR` | 字幕ファイルまたは HUD 画像をここに保存します |
| | `--ffmpeg PATH` | この ffmpeg を使います |
| `export_docs.py` | `-o OUTDIR` | ドキュメントの出力先。既定は注釈ファイルの隣 |
| | `--taxonomy MD` | 別のリストから用語と定義を取ります |

`SHOTNOTE_FFMPEG` にパスを設定すると `--ffmpeg` と同じ効果になります。自分の用語リストを使うには、このオプションを受け取る 3 つのスクリプトすべてに、同じファイルを `--taxonomy` で渡してください。

## 言語とフォント

ガイドは、指定した言語か、あなたが書いた言語で作られ、どちらも分からなければ英語になります。各技法は現地語の名前の横に英語の用語を残します。チュートリアルや動画モデルが使うのが英語の用語だからです: `로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)`。プロンプトのキーワードは常に英語です。`glossary.md` と `prompts.md` の見出しとラベルは、韓国語のガイドでは韓国語、それ以外のすべての言語では英語です。

### 出力言語

この README は [English](README.md)、[한국어](README.ko.md)、[简体中文](README.zh-CN.md)でも読めます。ガイド自体はどの言語でも書け、スクリプトには言語オプションがありません。言語は依頼の内容から決まります。

- **言語の選び方。** エージェントは、指定された言語を使い、指定がなければあなたが書いた言語を、それも分からなければ英語を使います。言語を選ぶには「日本語で説明して」「ガイドを簡体字中国語で作って」のように伝えてください。
- **エージェントが書くもの。** 各ショットの `explanation` と `glossary` の項目をその言語で書き、`annotations.json` の `language` フィールドに BCP 47 タグ（`en`、`ko`、`ja`、`zh-CN`）で記録します。既定は `en` です。完成したガイドの言語を変えるには、エージェントにこれらの文章と `language` を書き直してもらい、チェック、レンダリング、書き出しをもう一度行います。
- **常に英語のままのもの。** `tags` は標準の英語の用語で、`prompt_keywords` はどの言語でも英語です。HUD の `SHOT`、`FREEZE`、`SLOW`、`PROMPT` も常に英語です。
- **用語の行。** 英語以外のガイドでは、エージェントがすべてのタグに `glossary` の項目を用意し、現地語の `name` と短い `meaning` を書きます。HUD には `名前(英語の用語: 意味)` と表示され、現地語の名前がなければ `英語の用語 (意味)` と表示されます。用語の行の先頭のラベルは言語によって変わります。英語は `TERMS`、韓国語は `용어`、日本語は `用語` で、中国語を含むそれ以外の言語は `TERMS` です。
- **ドキュメント。** `glossary.md` と `prompts.md` は、`language` が `ko` なら韓国語の見出しとラベルを、それ以外の言語なら英語の見出しとラベルを使います。技法の名前、`glossary` に書いた定義、説明はガイドの言語になります。英語以外のガイドに、ある用語の項目がない場合、`glossary.md` は標準の用語リストの英語の定義を代わりに使い、英語の原文であることを示します。`prompts.md` の末尾のショットリストはプロンプトの文章なので、どの言語でも英語です。
- **フォント。** shotnote は、下の一覧のように `language` と文章に含まれる文字の種類からフォントを選びます。インストールされているどのフォントでもある文字を描けない場合、レンダリングはその文字を示して終了コード 1 で終わります。その文字を持つフォントを `--font` で指定して、もう一度レンダリングしてください。

shotnote は次のフォントを順に試し、文章のすべての文字を持つ最初のインストール済みフォントを使います。そのようなフォントがなければ、足りない文字が最も少ないフォントを使います。

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| 韓国語 | Pretendard, Pretendard Variable, Nanum Gothic, Apple SD Gothic Neo | Pretendard, Pretendard Variable, Malgun Gothic | Pretendard, Pretendard Variable, Noto Sans CJK KR, Noto Sans KR, NanumGothic |
| 日本語 | Hiragino Sans, Hiragino Kaku Gothic ProN | Yu Gothic, Meiryo, MS Gothic | Noto Sans CJK JP, Noto Sans JP, IPAGothic, TakaoPGothic |
| 中国語 | PingFang SC, Hiragino Sans GB, Heiti SC | Microsoft YaHei, SimHei | Noto Sans CJK SC, Noto Sans SC, WenQuanYi Zen Hei |
| その他 | Helvetica Neue, Helvetica, Arial, Arial Unicode MS | Segoe UI, Arial, Nirmala UI, Leelawadee UI | Noto Sans, DejaVu Sans, Liberation Sans, Noto Sans CJK KR |

繁体字中国語（`zh-Hant`、`zh-TW`、`zh-HK`、`zh-MO`）では、これらのフォントに繁体字版があればそれを使います。Debian や Ubuntu では、`sudo apt install fonts-noto-cjk` で Noto Sans CJK フォントを追加できます。

フォントを自分で選ぶには、インストール済みのフォント名かファイルを渡します: `--font "Noto Sans CJK KR"` または `--font ~/fonts/MyFont.otf`。どのフォントでもある文字を描けない場合、レンダリングはどの文字かを示して終了コード 1 で終わります。

## 仕組み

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

用語は 1 つの[撮影用語の分類表](skills/shotnote/references/cinematography-taxonomy.md)から来ます。この分類表は、用語ごとに短い意味、やさしい説明、合うプロンプトのキーワードを示します。2 つの JSON ファイルの仕様は[データ形式](skills/shotnote/references/data-formats.md)にあります。

## 制限

- **カット検出は間違えることがあります。** 微妙なカットを見逃すことがあり、フラッシュやカメラの揺れでショットを分割することもあります。エージェントがすべてのショットの静止画を確認します。1 つの境界を直すには `--add-cut` と `--remove-cut` を、動画全体でカットを見逃したり余計に作ったりするときは `--threshold` を使います。短いディゾルブやフェードは見つかります。約 1 秒より長いディゾルブは、どの設定でもたいてい見つからず、ほとんどのワイプ、スライド、アイリスのトランジションも同様です。こうした箇所は `--add-cut` で指定してください。
- **静止画だけではカメラの動きを確定できません。** エージェントはショットごとに数枚のフレームを見るだけで、その間の動きは見えません。プッシュインとズームは同じように見えることがあります。
- **スローモーションはフレームを繰り返します。** shotnote はフレームの間の絵を新しく作らないので、遅く再生するほどフレームが飛び飛びに見えます。
- **学習用動画には一時的なディスク容量が必要です。** レンダリング中、音声は圧縮せずに保存されます。ステレオ 1 時間で約 1.4 GB です。終われば容量は解放されます。別のディスクを使うには `TMPDIR` を設定してください。
- **長い用語の行は途中で切れます。** ショットの技法が説明の下に収まらない場合、小さく描かれ、それでも収まらなければ後ろの技法が動画から省かれます。`glossary.md` と `prompts.md` には残ります。
- **音声は分析しません。** ビートに合わせて入ったカットを、そのようなカットとは認識しません。
- **読み取りは 1 つの解釈です。** 監督が意図したことではなく、そのショットがもたらす可能性の高い効果を説明します。
- **プロンプトのキーワードは見た目を表します。** 結果は動画モデルによって変わり、プロンプトに書いたレンズは求めるスタイルであって、測定値ではありません。

## 責任ある使い方

shotnote は分析と学習のためのツールです。著作権と、動画が置かれているプラットフォームの規約を守り、許可されたものだけをダウンロードしてください。2 つの動画にはどちらも元の映像が含まれているので、他人の動画に注釈を付けたものを許可なく再配布しないでください。技法は取り入れて、映像は自分で作りましょう。

## リポジトリの構成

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

`scripts/` のその他のファイルは、この 4 つのスクリプトが共有するモジュールです。

## 開発

```sh
python3 -m unittest discover -s tests -v                       # everything
python3 -m unittest discover -s tests -p 'test_study.py' -v    # one file
```

テストに必要なのは Python と ffmpeg だけです。サンプル動画は ffmpeg のテストソースから作ります。Pillow レンダラーのテストは、Pillow がインストールされていないとスキップされます。

自分の ffmpeg に libass がないときに、HUD を描く 2 つの方法を両方テストするには、libass を持つビルドを `.tools/ffmpeg/ffmpeg` に置き、`ffprobe` をその隣に置きます。このフォルダーは Git に無視され、テストが自動的に見つけます。`SHOTNOTE_FFMPEG=/path/to/ffmpeg` を設定すると、こちらが優先されます。

チェックアウトしたコードをエージェントで試すには、別のプロジェクトで `npx skills add /path/to/shotnote` を実行します。

## ライセンス

[MIT](LICENSE)
