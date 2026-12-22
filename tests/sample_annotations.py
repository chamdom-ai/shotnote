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
        "넓은 와이드 숏(Wide Shot)으로 공간 전체를 먼저 보여 줘 관객이 어디에 있는지 바로 알게 한다.",
        "A wide shot shows the whole space first, so the viewer knows right away where they are.",
        "wide establishing shot, static camera, soft daylight, 24mm",
    ),
    (
        ("Low Angle", "Dolly-In", "Hard Cut"),
        "로우 앵글(Low Angle)로 천천히 다가가는 달리 인(Dolly-In)이 인물을 크고 위압적으로 느끼게 한다.",
        "A slow dolly-in from a low angle makes the subject feel big and commanding.",
        "low-angle dolly-in, golden hour rim light, 35mm",
    ),
    (
        ("Close-Up", "Hard Cut"),
        "클로즈업(Close-Up)으로 갑자기 바짝 붙어 긴장감을 단번에 끌어올린다.",
        "A sudden close-up pulls the viewer in and raises the tension at once.",
        "close-up, hard cut, shallow depth of field, 85mm",
    ),
    (
        ("Whip Pan", "Jump Cut"),
        "휩 팬(Whip Pan)의 빠른 흔들림이 컷과 컷을 이어 붙여 속도감과 에너지를 만든다.",
        "The blur of a whip pan stitches the cuts together and builds speed and energy.",
        "whip pan, motion blur, fast-paced editing",
    ),
    (
        ("Extreme Close-Up", "Handheld", "Match Cut"),
        "익스트림 클로즈업(Extreme Close-Up)과 핸드헬드(Handheld)의 미세한 떨림이 현장에 있는 듯한 생생함을 준다.",
        "An extreme close-up with a slight handheld shake feels raw, as if you were standing right there.",
        "extreme close-up, handheld camera, natural light, macro lens",
    ),
    (
        ("High Angle", "Tracking Shot"),
        "하이 앵글(High Angle)에서 인물을 따라가는 트래킹 숏(Tracking Shot)으로, 넓은 공간 속에서 인물이 작고 외롭게 보이도록 만들어 감정의 거리를 벌린다.",
        "A tracking shot from a high angle follows the subject through a wide, empty space, making them look small and alone and keeping the viewer at a distance.",
        "high-angle tracking shot, overcast soft light, desaturated teal and orange grade, 28mm, cinematic",
    ),
    (
        ("Dutch Angle", "Slow Motion"),
        "기울어진 더치 앵글(Dutch Angle)과 슬로 모션(Slow Motion)이 불안하고 비현실적인 느낌을 준다.",
        "A tilted Dutch angle in slow motion makes the moment feel uneasy and unreal.",
        "dutch angle, slow motion, high contrast lighting",
    ),
    (
        ("Crane Shot", "Golden Hour", "Fade Out"),
        "크레인 숏(Crane Shot)으로 천천히 올라가며 골든 아워(Golden Hour)의 따뜻한 빛 속에서 이야기를 마무리한다.",
        "A crane shot rises slowly through warm golden-hour light and brings the story to a close.",
        "crane shot rising, golden hour, warm backlight, lens flare, fade out",
    ),
)

GLOSSARY_KO = {
    "Wide Shot": "인물 전체와 주변 공간까지 넓게 담는 화면. 어디서 벌어지는 일인지 알려 준다.",
    "Static Shot": "카메라를 움직이지 않고 고정한 화면. 화면 안의 움직임에 집중하게 된다.",
    "Low Angle": "카메라를 눈높이보다 낮게 두고 올려다보는 구도. 인물이 크고 강해 보인다.",
    "Dolly-In": "카메라 자체가 피사체 쪽으로 다가가는 움직임. 관객을 장면 안으로 끌어들인다.",
    "Hard Cut": "효과 없이 다음 화면으로 바로 넘어가는 가장 기본적인 편집.",
    "Close-Up": "얼굴이나 물건을 화면 가득 담는 크기. 작은 감정 변화까지 잘 보인다.",
    "Whip Pan": "카메라를 옆으로 아주 빠르게 휙 돌리는 움직임. 화면이 번지며 속도감이 생긴다.",
    "Jump Cut": "같은 장면의 중간을 잘라 내 화면이 툭 건너뛰는 편집. 조급함과 리듬을 만든다.",
    "Extreme Close-Up": "눈이나 손끝처럼 아주 작은 부분만 크게 보여 주는 화면.",
    "Handheld": "카메라를 손에 들고 찍어 화면이 살짝 흔들리는 촬영. 현장감이 생긴다.",
    "Match Cut": "모양이나 움직임이 닮은 두 화면을 이어 붙여 자연스럽게 연결하는 편집.",
    "High Angle": "카메라를 높이 두고 내려다보는 구도. 인물이 작고 약해 보인다.",
    "Tracking Shot": "움직이는 인물을 카메라가 함께 따라가며 찍는 화면.",
    "Dutch Angle": "카메라를 옆으로 기울여 수평선이 비스듬해진 구도. 불안한 느낌을 준다.",
    "Slow Motion": "실제보다 느리게 보여 주는 효과. 순간을 길게 늘려 강조한다.",
    "Crane Shot": "카메라가 크레인에 실려 위아래로 크게 움직이는 화면. 웅장한 느낌을 준다.",
    "Golden Hour": "해 뜬 직후나 해 지기 직전의 따뜻하고 부드러운 햇빛.",
    "Fade Out": "화면이 서서히 어두워지며 끝나는 전환. 이야기의 마침표가 된다.",
}


def build(shots_doc: dict[str, Any], language: str = "ko") -> dict[str, Any]:
    """An annotations.json document for the shots in `shots_doc` (the synthetic clip's eight)."""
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
            }
            for shot, entry in zip(shots, SHOTS)
        ],
    }
    if language == "ko":
        doc["glossary"] = dict(GLOSSARY_KO)
    return doc
