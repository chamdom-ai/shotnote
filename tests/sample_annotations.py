"""Hand-written annotations for the synthetic clip, in Korean and English, for end-to-end tests.

The clip is test patterns, so the readings are illustrative; what matters is that they
exercise the real constraints: 2 and 3 tags, long and short sentences, CJK and Latin text.
"""

from __future__ import annotations

from typing import Any

# One entry per shot of make_sample_video.SEGMENTS: tags, Korean, English, prompt keywords.
SHOTS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (
        ("Wide Shot", "Static Shot"),
        "공간 전체를 넓게 먼저 보여 줘, 지금 어디에 있는지 관객이 바로 알게 한다.",
        "A wide shot shows the whole space first, so the viewer knows right away where they are.",
        "wide establishing shot, static camera, soft daylight, 24mm",
    ),
    (
        ("Low Angle", "Dolly-In", "Hard Cut"),
        "카메라를 낮게 두고 천천히 다가가, 인물이 점점 크고 위압적으로 느껴지게 한다.",
        "A slow dolly-in from a low angle makes the subject feel big and commanding.",
        "low-angle dolly-in, golden hour rim light, 35mm",
    ),
    (
        ("Close-Up", "Hard Cut"),
        "갑자기 얼굴 가까이 바짝 붙어, 긴장감을 단번에 끌어올린다.",
        "A sudden close-up pulls the viewer in and raises the tension at once.",
        "close-up, hard cut, shallow depth of field, 85mm",
    ),
    (
        ("Whip Pan", "Jump Cut"),
        "카메라를 휙 돌려 화면을 번지게 하고 그 틈에 다음 장면으로 넘어가, 속도감과 에너지를 만든다.",
        "The blur of a whip pan stitches the cuts together and builds speed and energy.",
        "whip pan, motion blur, fast-paced editing",
    ),
    (
        ("Extreme Close-Up", "Handheld", "Match Cut"),
        "아주 작은 부분만 크게 잡고 화면을 살짝 떨리게 해, 바로 그 자리에 있는 듯 생생하게 느끼게 한다.",
        "An extreme close-up with a slight handheld shake feels raw, as if you were standing right there.",
        "extreme close-up, handheld camera, natural light, macro lens",
    ),
    (
        ("High Angle", "Tracking Shot"),
        "높은 곳에서 내려다보며 걸어가는 인물을 계속 따라가, 넓고 텅 빈 공간 속에서 인물이 작고 외롭게 보이게 하고 관객과의 거리도 멀찍이 벌려 놓는다.",
        "A tracking shot from a high angle follows the subject through a wide, empty space, making them look small and alone and keeping the viewer at a distance.",
        "high-angle tracking shot, overcast soft light, desaturated teal and orange grade, 28mm, cinematic",
    ),
    (
        ("Dutch Angle", "Slow Motion"),
        "수평선을 비스듬히 기울이고 움직임을 느리게 늘여, 불안하고 꿈속 같은 느낌을 준다.",
        "A tilted Dutch angle in slow motion makes the moment feel uneasy and unreal.",
        "dutch angle, slow motion, high contrast lighting",
    ),
    (
        ("Crane Shot", "Golden Hour", "Fade Out"),
        "카메라가 천천히 높이 올라가며 해 질 녘의 따뜻한 빛을 담아, 이야기를 차분하게 마무리한다.",
        "A crane shot rises slowly through warm golden-hour light and brings the story to a close.",
        "crane shot rising, golden hour, warm backlight, lens flare, fade out",
    ),
)

# Tag -> name in Korean, short meaning for the HUD, one-line definition for glossary.md.
GLOSSARY_KO = {
    "Wide Shot": {"name": "와이드 숏", "meaning": "인물과 주변 공간을 넓게 담는 화면", "definition": "인물 전체와 주변 공간까지 넓게 담는 화면. 어디서 벌어지는 일인지 알려 준다."},
    "Static Shot": {"name": "고정 숏", "meaning": "카메라를 움직이지 않는 화면", "definition": "카메라를 움직이지 않고 고정한 화면. 화면 안의 움직임에 집중하게 된다."},
    "Low Angle": {"name": "로우 앵글", "meaning": "카메라를 낮춰 올려다보는 구도", "definition": "카메라를 눈높이보다 낮게 두고 올려다보는 구도. 인물이 크고 강해 보인다."},
    "Dolly-In": {"name": "달리 인", "meaning": "카메라가 통째로 다가가는 움직임", "definition": "카메라 자체가 피사체 쪽으로 다가가는 움직임. 관객을 장면 안으로 끌어들인다."},
    "Hard Cut": {"name": "하드 컷", "meaning": "효과 없이 바로 넘어가는 편집", "definition": "효과 없이 다음 화면으로 바로 넘어가는 가장 기본적인 편집."},
    "Close-Up": {"name": "클로즈업", "meaning": "얼굴이나 물건을 화면 가득 담기", "definition": "얼굴이나 물건을 화면 가득 담는 크기. 작은 감정 변화까지 잘 보인다."},
    "Whip Pan": {"name": "휩 팬", "meaning": "카메라를 옆으로 휙 돌리는 움직임", "definition": "카메라를 옆으로 아주 빠르게 휙 돌리는 움직임. 화면이 번지며 속도감이 생긴다."},
    "Jump Cut": {"name": "점프 컷", "meaning": "중간을 잘라 툭 건너뛰는 편집", "definition": "같은 장면의 중간을 잘라 내 화면이 툭 건너뛰는 편집. 조급함과 리듬을 만든다."},
    "Extreme Close-Up": {"name": "익스트림 클로즈업", "meaning": "아주 작은 부분만 크게 잡기", "definition": "눈이나 손끝처럼 아주 작은 부분만 크게 보여 주는 화면."},
    "Handheld": {"name": "핸드헬드", "meaning": "손에 들고 찍어 흔들리는 화면", "definition": "카메라를 손에 들고 찍어 화면이 살짝 흔들리는 촬영. 현장감이 생긴다."},
    "Match Cut": {"name": "매치 컷", "meaning": "닮은 두 화면을 이어 붙이는 편집", "definition": "모양이나 움직임이 닮은 두 화면을 이어 붙여 자연스럽게 연결하는 편집."},
    "High Angle": {"name": "하이 앵글", "meaning": "카메라를 높여 내려다보는 구도", "definition": "카메라를 높이 두고 내려다보는 구도. 인물이 작고 약해 보인다."},
    "Tracking Shot": {"name": "트래킹 숏", "meaning": "움직이는 인물을 따라가며 찍기", "definition": "움직이는 인물을 카메라가 함께 따라가며 찍는 화면."},
    "Dutch Angle": {"name": "더치 앵글", "meaning": "수평선을 비스듬히 기울인 구도", "definition": "카메라를 옆으로 기울여 수평선이 비스듬해진 구도. 불안한 느낌을 준다."},
    "Slow Motion": {"name": "슬로 모션", "meaning": "실제보다 느리게 보여 주기", "definition": "실제보다 느리게 보여 주는 효과. 순간을 길게 늘려 강조한다."},
    "Crane Shot": {"name": "크레인 숏", "meaning": "카메라가 위아래로 크게 움직이는 화면", "definition": "카메라가 크레인에 실려 위아래로 크게 움직이는 화면. 웅장한 느낌을 준다."},
    "Golden Hour": {"name": "골든 아워", "meaning": "해 뜰 녘과 해 질 녘의 따뜻한 빛", "definition": "해 뜬 직후나 해 지기 직전의 따뜻하고 부드러운 햇빛."},
    "Fade Out": {"name": "페이드 아웃", "meaning": "화면이 서서히 어두워지는 전환", "definition": "화면이 서서히 어두워지며 끝나는 전환. 이야기의 마침표가 된다."},
}

# shot_id -> how a study video treats it when the annotations say so themselves (`directed=True`).
# Shots 3, 4, 5 and 7 are the clip's fast cuts; the rest are long enough to read.
STUDY = {
    2: {"study_mode": "slow", "slow_factor": 0.5},
    3: {"study_mode": "freeze", "freeze_duration": 2.0},
    4: {"study_mode": "slow", "slow_factor": 0.4},
    5: {"study_mode": "freeze"},
    6: {"study_mode": "freeze"},
    7: {"study_mode": "normal"},
}


def build(shots_doc: dict[str, Any], language: str = "ko", *, directed: bool = False) -> dict[str, Any]:
    """An annotations.json document for the shots in `shots_doc` (the synthetic clip's eight).

    With `directed`, shots carry the study fields of STUDY; without, a study video follows its automatic rule.
    """
    shots = shots_doc["shots"]
    if len(shots) != len(SHOTS):
        raise ValueError(f"expected {len(SHOTS)} shots, got {len(shots)}")
    text_index = {"ko": 1, "en": 2}[language]
    doc: dict[str, Any] = {
        "schema_version": 1,
        "language": language,
        "title": "shotnote sample clip",
        "shots": [
            {
                "shot_id": shot["shot_id"],
                "start": shot["start"],
                "end": shot["end"],
                "tags": list(entry[0]),
                "explanation": entry[text_index],
                "prompt_keywords": entry[3],
                **(STUDY.get(shot["shot_id"], {}) if directed else {}),
            }
            for shot, entry in zip(shots, SHOTS)
        ],
    }
    if language == "ko":
        doc["glossary"] = {tag: dict(entry) for tag, entry in GLOSSARY_KO.items()}
    return doc
