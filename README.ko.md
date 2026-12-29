# shotnote

[English](README.md) | **한국어** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

레퍼런스 영상 하나를 연출 가이드로 바꿔 줍니다.

![커피가 천천히 떨어지다가 위에서 본 커피잔이 나타나며 멈추는 장면](docs/demo/coffee.webp)

거품 사이의 짙은 원을 따라가 보세요. 컷이 바뀌면 바로 그 자리에 잔이 나타나요. 10초짜리 커피 광고에서 shotnote가 커피 줄기를 느리게 보여주고 매치 컷 순간을 멈춘 구간이에요.

<sub>Mixkit · [커피 줄기](https://mixkit.co/free-stock-video/filling-a-white-cup-of-coffee-236/) · [커피잔](https://mixkit.co/free-stock-video/cup-of-coffee-on-top-of-coffee-beans-4992/)</sub>

<details>
<summary>내보낸 프롬프트 키워드로 새 장면 만들기</summary>

![원본, shotnote의 슬로 모션 해설, 같은 기법을 적용한 새 장면](docs/demo/shotnote.webp)

첫 3초는 원본입니다. 0:03부터 shotnote가 영상을 느리게 재생하며 연출을 설명합니다. 0:09부터는 추출한 키워드를 달빛 아래 숲 장면에 적용했습니다. 두 영상은 AI로 생성한 이미지에 FFmpeg로 움직임을 더해 만들었습니다.

`slow zoom in, centered figure, strong backlight`

</details>

## 설치

```sh
npx skills add chamdom-ai/shotnote
```

[`skills`](https://github.com/vercel-labs/skills) 설치 도구는 Node.js 22.20 이상이 필요합니다. 현재 프로젝트에 설치하면서 어떤 에이전트에 설정할지 묻습니다. 직접 고르려면 이렇게 합니다.

| 대상 | 명령 |
| --- | --- |
| Claude Code | `npx skills add chamdom-ai/shotnote -a claude-code` |
| Codex | `npx skills add chamdom-ai/shotnote -a codex` |
| Cursor | `npx skills add chamdom-ai/shotnote -a cursor` |
| omp 등 `.agents/skills/`를 읽는 에이전트 | `npx skills add chamdom-ai/shotnote -a universal` |
| 여러 에이전트 한꺼번에 | `npx skills add chamdom-ai/shotnote -a claude-code -a codex` |
| 이 컴퓨터의 모든 프로젝트 | Claude Code, Codex, Cursor 명령에 `-g` 추가 |
| 질문 없이 설치 | `-y` 추가 |
| 심볼릭 링크 대신 복사 | `--copy` 추가 |

설치 전에 내용을 보려면 `npx skills add chamdom-ai/shotnote --list`를 실행합니다. Node.js 없이 설치하려면 `skills/shotnote` 폴더를 에이전트의 스킬 폴더에 복사합니다. 에이전트가 새 스킬을 알아보지 못하면 에이전트를 다시 시작합니다.

## 결과물

shotnote는 [Agent Skill](https://agentskills.io)입니다. 코딩 에이전트에게 영상을 주면 영상을 샷 단위로 나누고 `study.mp4`를 돌려줍니다. `study.mp4`는 같은 영상이지만, 시간이 필요한 샷에서는 멈추거나 느린 화면으로 넘어갑니다. 화면 위에 올라가는 글자(HUD)가 그 샷에 어떤 연출이 들어갔는지 쉬운 말로 알려 주고, 그 아래에서 각 기법을 뭐라고 부르는지와 그 이름이 무슨 뜻인지 보여 줍니다.

영화 공부를 따로 하지 않은 사람을 위한 도구입니다. 어떤 영상이 좋아 보이는데, 그 영상이 무엇을 하고 있는지, 그리고 그걸 어떻게 요청해야 하는지 알고 싶을 때 씁니다.

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

The camera looks up and creeps closer, so he seems to grow more dangerous with every step.
TERMS  Low Angle (camera looks up at the subject)  ·  Dolly-In (the whole camera moves closer)
```

같은 샷을 한국어 가이드로 보면 이렇습니다.

```text
SHOT 02/08   00:02.00 – 00:03.50 · 1.50s                                      ▶ 0.5x SLOW

                                      (your video)

카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.
용어  로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)  ·  달리 인(Dolly-In: 카메라가 직접 다가가는 움직임)
```

이 밖에도 같은 HUD를 원래 속도로 입힌 영상, 이 영상이 쓰는 기법 용어집, 그리고 AI 영상 모델에 바로 붙여 넣을 수 있는 샷별 프롬프트를 받습니다.

## 요구 사항

| | 용도 |
| --- | --- |
| Python 3.10 이상 | 모든 기능. 스크립트는 표준 라이브러리만 사용 |
| `ffmpeg`, `ffprobe` | 모든 기능 |
| 이미지를 열 수 있는 에이전트 | 샷 읽기 |
| [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) (선택) | 로컬 파일 대신 영상 URL 사용 |
| [Pillow](https://python-pillow.org) (선택) | ffmpeg에 libass가 없을 때 Windows나 Linux에서 HUD 그리기 |

Homebrew 기본 `ffmpeg`는 자막을 그리는 라이브러리인 libass 없이 빌드되어 있습니다. 다시 설치할 필요는 없습니다. shotnote는 Homebrew의 별도 패키지인 `ffmpeg-full`을 포함해 libass가 있는 ffmpeg를 찾으면 그것을 씁니다. 없으면 HUD를 이미지로 그립니다. macOS에서는 시스템 글자 엔진을 쓰므로 설치할 것이 없고, 다른 곳에서는 Pillow(`python3 -m pip install pillow`)를 씁니다. 이모지나 가변 폰트처럼 libass가 그리지 못하는 것이 있을 때도 스스로 이미지 방식으로 바꿉니다.

API 키나 유료 서비스는 필요 없습니다. 스크립트는 사용자 컴퓨터에서 동작하고, 영상 URL을 줄 때만 네트워크를 씁니다. 다만 에이전트는 영상의 정지 프레임을 보기 때문에, 그 프레임은 에이전트가 쓰는 모델 제공자에게 전달됩니다.

## 사용법

에이전트에게 이렇게 요청합니다.

```text
~/Videos/perfume-ad.mp4에 shotnote 써 줘
```

```text
이 영상을 shotnote로 분석하고 한국어로 설명해 줘: https://example.com/watch/123
```

```text
trailer.mp4의 shotnote 가이드에서 12번 샷은 칼이 닿는 프레임에서 멈추고, 15번 샷은 원래 속도로 재생해 줘.
```

```text
이 영상은 이미 reav로 분석해 뒀어. 폴더는 ./reav-out이야. 이걸로 shotnote 가이드 만들어 줘.
```

### 결과물

모든 파일은 `shotnote-out/<name>/`에 생깁니다.

| 파일 | 내용 |
| --- | --- |
| `study.mp4` | 가이드 본체. 먼저 볼 영상입니다. 시간이 필요한 샷에서 멈추거나 느려집니다 |
| `annotated.mp4` | 같은 HUD를 원래 속도와 원래 소리로 입힌 영상 |
| `glossary.md` | 이 영상이 쓰는 기법. 기법마다 설명과 그 기법이 쓰인 샷 목록이 붙습니다 |
| `prompts.md` | 샷별 프롬프트, 그리고 전체 시퀀스를 하나의 샷 목록으로 정리한 것 |
| `shots.json`, `keyframes/` | 검출된 샷. 샷마다 정지 이미지 하나와 첫/중간/마지막 프레임을 이어 붙인 스트립이 있습니다 |
| `annotations.json` | 에이전트가 쓴 내용. [가이드 바꾸기](#가이드-바꾸기)를 참고하세요 |

`glossary.md`의 한 항목:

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

한국어 가이드에서는 같은 항목의 제목이 `로우 앵글 (Low Angle)`이 되고, 내용도 한국어로 나옵니다.

`prompts.md`의 한 항목:

````markdown
## Shot 3 · 00:03.50 – 00:04.00 · 0.50s · Fast cut

**Tags:** Close-Up · Hard Cut

**Why it works:** A sudden close-up pulls the viewer in and raises the tension at once.

```text
close-up, hard cut, shallow depth of field, 85mm
```
````

### 입력: 영상, 또는 이미 해 둔 분석

- **단독 사용.** 영상 파일에서 시작합니다. `yt-dlp`가 있으면 URL도 됩니다. 컷은 shotnote가 ffmpeg로 찾습니다.
- **연동.** 다른 도구가 이미 만든 폴더에서 시작하면, shotnote가 그 폴더의 샷 시간과 메모를 다시 씁니다. 그 도구가 설치되어 있을 필요는 없습니다.

| 도구 | 넘길 폴더에 들어 있는 것 |
| --- | --- |
| [reav](https://github.com/kunchenguid/reav) | `manifest.json`, `summary.md`, `measures/`. 분석이 끝났으면 `board.json`도 있음 |
| [rea-video](https://github.com/JuneYaooo/rea-video), 또는 [VIDEO.md 형식](https://github.com/videomd/videomd/blob/main/docs/spec.md)으로 결과를 쓰는 다른 도구 | `VIDEO.md`. rea-video라면 `breakdown.json`, `report.md`도 있음 |

HUD는 원본 영상 위에 올라가므로 원본 파일을 준비해 두세요. shotnote가 원본을 스스로 찾는 경우는 두 가지입니다. 영상이 폴더 안에 있을 때(reav는 사본을 폴더에 둡니다), 또는 rea-video가 이 컴퓨터에서 그 영상을 분석했을 때입니다. 그 밖에는 에이전트가 파일을 물어봅니다(스크립트를 직접 실행할 때는 `--video PATH`). 폴더에 경로가 적혀 있다는 이유만으로 다른 곳에 있는 영상을 열지는 않습니다.

### 가이드가 멈추고 느려지는 방식

`study.mp4`에서 각 샷은 다음 세 가지 중 하나로 재생됩니다. 샷마다 에이전트가 고릅니다.

- **그대로 재생.** 글을 읽으면서 화면도 볼 만큼 샷이 길 때.
- **정지(프리즈).** 구도, 디테일, 자세처럼 한 장의 그림을 볼 때. 샷이 중간 프레임까지 재생되다가 거기서 `FREEZE` 배지와 함께 글을 읽을 시간만큼 멈추고, 다시 재생됩니다. 타격 순간처럼 다른 프레임이 요점을 더 잘 보여 주면 에이전트가 그 프레임에서 멈춥니다. 멈춘 동안에는 소리가 없고, 정지 시간은 1.5초에서 10초입니다.
- **슬로 모션.** 카메라 움직임, 빠른 액션, 전환처럼 움직이는 것을 따라 볼 때. 샷 전체가 느리게, 기본값은 절반 속도로 재생되고, `0.5x SLOW`처럼 속도를 보여 주는 배지가 붙습니다. 소리도 함께 느려지지만 음높이는 그대로입니다. 느리게 해도 읽기에 너무 짧으면, 같은 방식으로 고른 프레임에서 한 번 더 멈춥니다.

에이전트가 샷의 방식을 정하지 않으면 규칙이 정합니다. 1.2초보다 짧은 샷은 기법 중 하나가 카메라 움직임이면 느려지고, 아니면 멈춥니다. 그보다 긴 샷은 그대로 재생됩니다.

**`study.mp4`는 원본보다 몇 배 길어진다고 생각하세요.** 1~2초마다 컷이 바뀌는 영상이라면 읽을 시간을 위해 멈추기 때문에 약 네 배가 됩니다. 해설과 용어에 있는 라틴 문자 30자, 또는 한글·일본어·중국어 글자 15자마다 1초를 둡니다. 속도를 바꾸려면 `--read-speed`로 렌더링합니다. 45면 덜 멈추고, 20이면 더 오래 멈춥니다. `annotations.json`의 글을 짧게 써도 빨라집니다.

`annotated.mp4`는 멈추거나 느려지지 않습니다. HUD와 문서에 나오는 타임코드는 원본 영상과 `annotated.mp4`에서의 위치입니다. 더 길게 늘어난 `study.mp4`에서는 샷 번호로 찾으세요.

### 가이드 바꾸기

에이전트에게 요청하거나 `annotations.json`을 직접 고친 뒤, 검사하고 다시 렌더링합니다. 보이는 결과는 다음 필드가 정합니다.

| 필드 | 역할 |
| --- | --- |
| `explanation` | 샷에 대한 한 문장 |
| `tags` | 용어 줄에 나오는 기법 두세 개. 영어 이름으로 씁니다 |
| `study_mode` | `normal`, `freeze`, `slow` 중 하나 |
| `freeze_at` | 멈출 순간. 원본 영상 시작부터의 초. 빼 두면 샷 중간에서 멈춥니다 |
| `freeze_duration` | 정지하거나 느려지는 샷이 몇 초 멈출지. 빼 두면 글을 읽는 데 걸리는 만큼 멈춥니다 |
| `slow_factor` | 느려지는 샷의 재생 속도. `0.5`는 절반 속도 |
| `glossary` | `tags`에 쓴 이름 아래 기법마다 하나씩 두는 항목. 해당 언어의 `name`, HUD용 짧은 `meaning`, `glossary.md`용 긴 `definition` |
| `prompt_keywords` | `prompts.md`에 들어가는 프롬프트. `--show-prompt`로 렌더링하면 영상에도 나옵니다 |

모든 필드와 제한은 [데이터 형식](skills/shotnote/references/data-formats.md)에 있습니다.

### 스크립트 직접 실행하기

에이전트가 하는 일은 샷을 보고 `annotations.json`을 쓰는 것입니다. 나머지는 명령 다섯 개이며, 아래는 이 저장소를 클론한 곳에서 실행하는 예입니다.

```sh
# 1. 샷 찾기
python3 skills/shotnote/scripts/extract_shots.py video.mp4 -o shotnote-out/video

# 2. shotnote-out/video/annotations.json 작성 (형식: skills/shotnote/references/data-formats.md)

# 3. 검사
python3 skills/shotnote/scripts/validate_annotations.py shotnote-out/video/annotations.json \
  --shots shotnote-out/video/shots.json

# 4. study.mp4, 이어서 annotated.mp4 렌더링
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json --mode study
python3 skills/shotnote/scripts/render_overlay.py video.mp4 shotnote-out/video/annotations.json

# 5. glossary.md, prompts.md 작성 (렌더링한 영상 이름을 적으므로 마지막에)
python3 skills/shotnote/scripts/export_docs.py shotnote-out/video/annotations.json
```

전체 옵션:

| 스크립트 | 옵션 | 효과 |
| --- | --- | --- |
| `extract_shots.py` | `-o OUTDIR` | 결과를 둘 곳. 기본값은 `shotnote-out/<name>/` |
| | `--threshold FLOAT` | 컷 감지 민감도. 기본값 1.2. 영상 전체에서 컷을 놓치면 0.9, 플래시나 카메라 흔들림 때문에 샷이 쪼개지면 2를 시도 |
| | `--min-shot SECONDS` | 이보다 짧은 조각은 이웃 샷에 합침. 기본값 0.2 |
| | `--add-cut SECONDS` | 이 시간에서 새 샷을 시작. 여러 번 쓸 수 있음 |
| | `--remove-cut SECONDS` | 이 시간에 가장 가까운 컷을 제거. 최대 0.5초 거리까지. 여러 번 쓸 수 있음. 실행할 때마다 검출된 컷에서 다시 시작하므로, 유지할 수정은 매번 다시 지정 |
| | `--from {auto,video,reav,rea-video}` | 입력 종류가 인식되지 않을 때 직접 지정 |
| | `--video PATH` | 분석 폴더에 쓸 원본 영상 |
| | `--keyframe-width PX` | 정지 이미지 너비. 기본값 640 |
| | `--no-strip` | 첫/중간/마지막 스트립 생략 |
| | `--ffmpeg PATH` | 이 ffmpeg 사용 |
| `validate_annotations.py` | `--shots SHOTS_JSON` | 주석이 이 샷 목록과 맞는지도 검사 |
| | `--allow-partial` | 일부 샷을 건너뛴 파일도 허용 |
| | `--taxonomy MD` | 다른 용어 목록으로 태그 검사 |
| | `--json` | 결과를 JSON으로 출력 |
| `render_overlay.py` | `-o OUT.mp4` | 결과의 이름이나 위치를 바꿈 |
| | `--mode {overlay,study}` | `overlay`는 `annotated.mp4`, `study`는 `study.mp4`를 만듦. 기본값 `overlay` |
| | `--show-prompt` | 프롬프트 키워드를 HUD에 추가. 학습 영상은 이 키워드를 읽을 시간을 더 주지 않으므로, 같이 읽고 싶으면 `--read-speed`를 낮춤 |
| | `--study-auto {motion,freeze,slow,off}` | `study_mode`가 없는 짧은 샷을 `study` 모드가 어떻게 다룰지. 카메라 움직임은 느리게 하고 나머지는 멈추기, 전부 멈추기, 전부 느리게, 아무것도 안 하기. 기본값 `motion` |
| | `--fast-threshold SECONDS` | 이보다 짧은 샷을 짧은 샷으로 봄. 기본값 1.2 |
| | `--read-speed COLUMNS` | 1초에 읽는 글자 양. 기본값 30컬럼, 즉 라틴 문자 30자 또는 한글·일본어·중국어 글자 15자. 낮출수록 정지가 길어지며 한 번에 최대 10초. 0이면 정지 샷은 `--freeze-duration`만큼 멈추고, 느려지는 샷은 `freeze_duration`이 있을 때만 멈춤 |
| | `--freeze-duration SECONDS` | `freeze_duration`이 없는 정지 샷이 최소한 멈추는 시간. 기본값 1.5 |
| | `--slow-factor FACTOR` | `slow_factor`가 없는 느려지는 샷의 재생 속도. 기본값 0.5. 아주 짧은 샷은 더 느려짐 |
| | `--font NAME_OR_PATH` | HUD 폰트 |
| | `--taxonomy MD` | HUD의 짧은 뜻과 어떤 용어가 카메라 움직임인지를 다른 목록에서 가져옴 |
| | `--renderer {auto,ass,coretext,pillow}` | HUD를 그리는 방식을 하나로 고정: libass, macOS, Pillow |
| | `--crf N` | 영상 품질. 기본값 20. 낮을수록 화질이 좋고 파일이 커짐 |
| | `--keep-hud DIR` | 자막 파일이나 HUD 이미지를 여기에 저장 |
| | `--ffmpeg PATH` | 이 ffmpeg 사용 |
| `export_docs.py` | `-o OUTDIR` | 문서를 둘 곳. 기본값은 주석 파일 옆 |
| | `--taxonomy MD` | 다른 목록에서 용어와 정의를 가져옴 |

`SHOTNOTE_FFMPEG`에 경로를 지정하면 `--ffmpeg`와 같습니다. 직접 만든 용어 목록을 쓰려면, 이 옵션을 받는 세 스크립트 모두에 같은 파일을 `--taxonomy`로 넘깁니다.

## 언어와 폰트

가이드는 요청한 언어, 또는 사용자가 쓰는 언어로 나오고, 알 수 없으면 영어로 나옵니다. 각 기법은 현지 이름 옆에 영어 용어를 함께 둡니다. 튜토리얼과 영상 모델이 쓰는 말이 영어 용어이기 때문입니다: `로우 앵글(Low Angle: 카메라를 낮춰 올려다보는 구도)`. 프롬프트 키워드는 항상 영어입니다. `glossary.md`와 `prompts.md`의 제목과 라벨은 한국어 가이드에서는 한국어이고, 그 밖의 모든 언어에서는 영어입니다.

### 출력 언어

이 README는 [English](README.md), [日本語](README.ja.md), [简体中文](README.zh-CN.md)로도 볼 수 있습니다. 가이드 자체는 어떤 언어로든 쓸 수 있고, 스크립트에는 언어 옵션이 없습니다. 언어는 요청에서 정해집니다.

- **언어 선택.** 에이전트는 사용자가 지정한 언어를 쓰고, 지정이 없으면 사용자가 쓴 언어를, 그것도 알 수 없으면 영어를 씁니다. 언어를 고르려면 "일본어로 설명해 줘", "가이드를 중국어 간체로 만들어 줘"처럼 말하면 됩니다.
- **에이전트가 쓰는 것.** 각 샷의 `explanation`과 `glossary` 항목을 그 언어로 쓰고, `annotations.json`의 `language` 필드에 BCP 47 태그(`en`, `ko`, `ja`, `zh-CN`)로 기록합니다. 기본값은 `en`입니다. 완성된 가이드의 언어를 바꾸려면 에이전트에게 이 글들과 `language`를 다시 쓰게 한 뒤, 검사·렌더링·내보내기를 다시 합니다.
- **항상 영어로 남는 것.** `tags`는 표준 영어 용어이고, `prompt_keywords`는 어떤 언어에서도 영어입니다. HUD의 `SHOT`, `FREEZE`, `SLOW`, `PROMPT`도 항상 영어입니다.
- **용어 줄.** 영어가 아닌 가이드에서는 에이전트가 모든 태그에 `glossary` 항목을 두고, 현지 `name`과 짧은 `meaning`을 적습니다. HUD에는 `이름(영어 용어: 뜻)`으로 나오고, 현지 이름이 없으면 `영어 용어 (뜻)`으로 나옵니다. 용어 줄 앞의 라벨은 언어를 따릅니다. 영어는 `TERMS`, 한국어는 `용어`, 일본어는 `用語`이고, 중국어를 포함한 그 밖의 언어는 `TERMS`입니다.
- **문서.** `glossary.md`와 `prompts.md`는 `language`가 `ko`이면 한국어 제목과 라벨을, 그 밖의 언어이면 영어 제목과 라벨을 씁니다. 기법 이름, `glossary`에 쓴 정의, 해설은 가이드 언어로 나옵니다. 영어가 아닌 가이드에 어떤 용어의 항목이 없으면, `glossary.md`는 표준 용어 목록의 영어 정의를 대신 쓰고 영어 원문이라고 표시합니다. `prompts.md` 끝의 샷 목록은 프롬프트 텍스트라서 어떤 언어에서도 영어입니다.
- **폰트.** shotnote는 아래 목록처럼 `language`와 글에 쓰인 문자 체계를 보고 폰트를 고릅니다. 설치된 폰트 중 어떤 것도 어떤 글자를 그리지 못하면, 렌더링이 그 글자를 알려 주고 상태 코드 1로 끝납니다. 그 글자가 있는 폰트를 `--font`로 지정해 다시 렌더링하세요.

shotnote는 아래 폰트를 순서대로 시도하고, 글의 모든 글자를 가진 첫 번째 설치된 폰트를 씁니다. 그런 폰트가 없으면 빠진 글자가 가장 적은 폰트를 씁니다.

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| 한국어 | Pretendard, Pretendard Variable, Nanum Gothic, Apple SD Gothic Neo | Pretendard, Pretendard Variable, Malgun Gothic | Pretendard, Pretendard Variable, Noto Sans CJK KR, Noto Sans KR, NanumGothic |
| 일본어 | Hiragino Sans, Hiragino Kaku Gothic ProN | Yu Gothic, Meiryo, MS Gothic | Noto Sans CJK JP, Noto Sans JP, IPAGothic, TakaoPGothic |
| 중국어 | PingFang SC, Hiragino Sans GB, Heiti SC | Microsoft YaHei, SimHei | Noto Sans CJK SC, Noto Sans SC, WenQuanYi Zen Hei |
| 기타 | Helvetica Neue, Helvetica, Arial, Arial Unicode MS | Segoe UI, Arial, Nirmala UI, Leelawadee UI | Noto Sans, DejaVu Sans, Liberation Sans, Noto Sans CJK KR |

번체 중국어(`zh-Hant`, `zh-TW`, `zh-HK`, `zh-MO`)에서는 이 폰트들에 번체 버전이 있으면 그것을 씁니다. Debian이나 Ubuntu에서는 `sudo apt install fonts-noto-cjk`로 Noto Sans CJK 폰트를 추가할 수 있습니다.

폰트를 직접 고르려면 설치된 폰트 이름이나 파일을 넘깁니다: `--font "Noto Sans CJK KR"` 또는 `--font ~/fonts/MyFont.otf`. 어떤 폰트도 어떤 글자를 그리지 못하면, 렌더링이 어느 글자인지 알려 주고 상태 코드 1로 끝납니다.

## 동작 방식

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

용어는 하나의 [촬영 용어 분류표](skills/shotnote/references/cinematography-taxonomy.md)에서 옵니다. 이 분류표는 용어마다 짧은 뜻, 쉬운 설명, 어울리는 프롬프트 키워드를 줍니다. 두 JSON 파일의 명세는 [데이터 형식](skills/shotnote/references/data-formats.md)에 있습니다.

## 한계

- **컷 검출은 틀릴 수 있습니다.** 미묘한 컷을 놓칠 수 있고, 플래시나 카메라 흔들림에서 샷을 쪼갤 수 있습니다. 에이전트가 모든 샷의 정지 이미지를 확인합니다. 경계 하나를 고칠 때는 `--add-cut`과 `--remove-cut`을, 영상 전체에서 컷을 놓치거나 잘못 만들 때는 `--threshold`를 씁니다. 짧은 디졸브와 페이드는 찾습니다. 약 1초보다 긴 디졸브는 어떤 설정에서도 대개 찾지 못하고, 대부분의 와이프, 슬라이드, 아이리스 전환도 마찬가지입니다. 이런 곳은 `--add-cut`으로 표시하세요.
- **정지 이미지만으로는 카메라 움직임을 확정할 수 없습니다.** 에이전트는 샷마다 몇 장의 프레임만 보고, 그 사이의 움직임은 보지 못합니다. 푸시 인과 줌은 같아 보일 수 있습니다.
- **슬로 모션은 프레임을 반복합니다.** shotnote는 프레임 사이의 그림을 새로 만들지 않으므로, 느리게 재생할수록 프레임이 뚝뚝 끊겨 보입니다.
- **학습 영상은 임시 디스크 공간이 필요합니다.** 렌더링하는 동안 소리를 압축하지 않은 채로 저장합니다. 스테레오 1시간이면 약 1.4 GB입니다. 끝나면 공간은 다시 비워집니다. 다른 디스크를 쓰려면 `TMPDIR`을 지정하세요.
- **긴 용어 줄은 잘립니다.** 샷의 기법들이 해설 아래에 들어가지 않으면 더 작게 그려지고, 그래도 안 되면 뒤쪽 기법이 영상에서 빠집니다. `glossary.md`와 `prompts.md`에는 그대로 남습니다.
- **소리는 분석하지 않습니다.** 비트에 맞춰 들어간 컷을 그런 컷으로 알아보지 못합니다.
- **해석은 하나의 해석입니다.** 감독이 의도한 것이 아니라, 그 샷이 줄 가능성이 높은 효과를 설명합니다.
- **프롬프트 키워드는 느낌을 설명합니다.** 결과는 영상 모델마다 다르고, 프롬프트의 렌즈는 요청하는 스타일이지 측정값이 아닙니다.

## 책임 있는 사용

shotnote는 분석과 학습을 위한 도구입니다. 저작권과 영상이 올라온 플랫폼의 약관을 지키고, 허락된 것만 내려받으세요. 두 영상 모두 원본 영상을 담고 있으므로, 다른 사람의 영상에 주석을 단 사본을 허락 없이 다시 배포하지 마세요. 기법은 가져가고, 그림은 직접 만드세요.

## 저장소 구조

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

`scripts/`의 나머지 파일은 이 네 스크립트가 함께 쓰는 모듈입니다.

## 개발

```sh
python3 -m unittest discover -s tests -v                       # everything
python3 -m unittest discover -s tests -p 'test_study.py' -v    # one file
```

테스트에는 Python과 ffmpeg만 필요합니다. 샘플 영상은 ffmpeg의 테스트 소스로 만듭니다. Pillow 렌더러 테스트는 Pillow가 설치되어 있지 않으면 건너뜁니다.

자신의 ffmpeg에 libass가 없을 때 HUD를 그리는 두 방식을 모두 테스트하려면, libass가 있는 빌드를 `.tools/ffmpeg/ffmpeg`에 두고 `ffprobe`를 옆에 둡니다. 이 폴더는 Git이 무시하고, 테스트가 알아서 찾습니다. `SHOTNOTE_FFMPEG=/path/to/ffmpeg`를 지정하면 이보다 우선합니다.

체크아웃한 코드를 에이전트에서 시험하려면 다른 프로젝트에서 `npx skills add /path/to/shotnote`를 실행합니다.

## 라이선스

[MIT](LICENSE)
