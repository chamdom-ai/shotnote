import helpers

import contextlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import export_docs
from _common import TAXONOMY_PATH, load_taxonomy
from export_docs import is_fast_cut
from hud import build_cards

MINI = helpers.FIXTURES / "taxonomy_mini.md"


def shot(shot_id, start, end, tags, explanation="The viewer feels close.", prompt="close-up, 35mm"):
    return {
        "shot_id": shot_id, "start": start, "end": end, "tags": tags,
        "explanation": explanation, "prompt_keywords": prompt,
    }


def document(*shots, **fields):
    return {"schema_version": 1, "language": "en", "shots": list(shots), **fields}


def split_markdown(text):
    """(lines outside code fences, contents of each fenced block), by the CommonMark fence rule."""
    prose, blocks, fence, body = [], [], None, []
    for line in text.split("\n"):
        ticks = re.match(r"`{3,}", line)
        if fence is None and ticks and "`" not in line[ticks.end():]:
            fence, body = ticks.group(), []
        elif fence is not None and re.fullmatch(r"`{%d,}\s*" % len(fence), line):
            blocks.append("\n".join(body))
            fence = None
        elif fence is not None:
            body.append(line)
        else:
            prose.append(line)
    assert fence is None, "unclosed code fence"
    return prose, blocks


def headings(text):
    return [line for line in split_markdown(text)[0] if line.startswith("#")]


def rendered(markdown):
    """What inline Markdown shows once every backslash escape is resolved."""
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", markdown)


def section(text, heading):
    """The body under a heading, up to the next heading of the same or a higher level."""
    lines = text.split("\n")
    start = lines.index(heading) + 1
    level = len(heading) - len(heading.lstrip("#"))
    end = next((i for i in range(start, len(lines)) if re.match(r"#{1,%d} " % level, lines[i])), len(lines))
    return "\n".join(lines[start:end]).strip()


class ExportDocsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="export-docs-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def save(self, doc):
        source = self.dir / "annotations.json"
        source.write_text(json.dumps(doc), encoding="utf-8")
        return source

    def export(self, doc, *options, taxonomy=MINI):
        """Run the command in this process, which is much faster than starting Python per test."""
        args = [str(self.save(doc)), "--taxonomy", str(taxonomy), *map(str, options)]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = export_docs.main(args)
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())

    def have_videos(self, *names):
        """Leave exactly these rendered videos beside annotations.json."""
        for name in ("annotated.mp4", "study.mp4"):
            (self.dir / name).unlink(missing_ok=True)
        for name in names:
            (self.dir / name).touch()

    def read(self, name, folder=None):
        return ((folder or self.dir) / name).read_bytes().decode("utf-8")

    def glossary(self, doc):
        self.export(doc)
        return self.read("glossary.md")

    def prompts(self, doc):
        self.export(doc)
        return self.read("prompts.md")


class GlossaryTest(ExportDocsTest):
    def test_lists_only_used_terms_grouped_in_taxonomy_order(self):
        text = self.glossary(document(
            shot(1, 0, 2, ["Hard Cut", "Dolly-In"]),
            shot(2, 2, 4, ["Hard Cut", "Close-Up"]),
        ))
        self.assertEqual(headings(text), [
            "# Glossary",
            "## Shot Size", "### Close-Up",
            "## Camera Movement", "### Dolly-In",
            "## Editing", "### Hard Cut",
        ])
        for unused in ("Wide Shot", "Low Angle", "Static Shot"):
            self.assertNotIn(unused, text)

    def test_entry_carries_definition_aliases_and_copyable_keywords(self):
        body = section(self.glossary(document(shot(1, 0, 2, ["Dolly-In", "Hard Cut"]))), "### Dolly-In")
        self.assertIn("The camera rolls toward the subject, pulling the viewer into the moment.", body)
        self.assertIn("**Also called:** Push-In, Track-In", body)
        self.assertEqual(split_markdown(body)[1], ["slow dolly-in, camera pushes forward"])

    def test_aliases_and_spelling_variants_fold_into_the_canonical_term(self):
        text = self.glossary(document(
            shot(1, 0, 2, ["dolly in", "CU"]),
            shot(2, 2, 4, ["Push-In", "Close-Up"]),
            shot(3, 4, 6, ["Dolly-In", "CU"]),
        ))
        self.assertEqual([h for h in headings(text) if h.startswith("### ")], ["### Close-Up", "### Dolly-In"])
        dolly = section(text, "### Dolly-In")
        self.assertIn("**Tagged in this video as:** dolly in, Push-In\n", dolly)
        self.assertIn("**Seen in 3 of 3 shots:** 1 (00:00.00), 2 (00:02.00), 3 (00:04.00)", dolly)
        self.assertIn("**Tagged in this video as:** CU\n", section(text, "### Close-Up"))

    def test_shot_references_follow_the_uses(self):
        text = self.glossary(document(
            shot(1, 0, 2, ["Hard Cut", "Low Angle"]),
            shot(2, 2, 3.5, ["Hard Cut", "Close-Up"]),
            shot(3, 3.5, 64.25, ["Static Shot", "Close-Up"]),
            shot(4, 64.25, 70, ["Hard Cut", "Low Angle"]),
        ))
        self.assertIn("**Seen in 3 of 4 shots:** 1 (00:00.00), 2 (00:02.00), 4 (01:04.25)", section(text, "### Hard Cut"))
        self.assertIn("**Seen in 2 of 4 shots:** 2 (00:02.00), 3 (00:03.50)", section(text, "### Close-Up"))
        self.assertIn("**Seen in 1 of 4 shots:** 3 (00:03.50)", section(text, "### Static Shot"))

    def test_localized_definition_replaces_the_taxonomy_text(self):
        korean = "카메라가 인물 쪽으로 다가가는 움직임. 순간에 빨려 드는 느낌을 준다."
        proc = self.export(document(
            shot(1, 0, 2, ["Dolly-In", "Hard Cut"], "천천히 다가가(Dolly-In) 긴장을 쌓는다."),
            language="ko", glossary={"push in": korean},
        ))
        text = self.read("glossary.md")
        dolly = section(text, "### Dolly-In")
        self.assertIn(korean, dolly)
        self.assertNotIn("The camera rolls toward", dolly)
        self.assertIn("Push-In, Track-In", dolly)
        self.assertIn("One shot is replaced by the next at once", section(text, "### Hard Cut"))
        self.assertIn("English definition used, no ko entry in 'glossary': Hard Cut", proc.stdout)

    def test_unknown_tags_end_up_in_other(self):
        proc = self.export(document(
            shot(1, 0, 2, ["Whip Zoom", "Hard Cut"]),
            shot(2, 2, 4, ["Bullet Time", "whip-zoom"]),
            glossary={"Bullet Time": "Time freezes while the camera keeps moving."},
        ))
        text = self.read("glossary.md")
        self.assertEqual(headings(text)[1:], [
            "## Editing", "### Hard Cut", "## Other", "### Whip Zoom", "### Bullet Time",
        ])
        whip = section(text, "### Whip Zoom")
        self.assertIn("No definition.", whip)
        self.assertIn("**Tagged in this video as:** whip-zoom", whip)
        self.assertIn("**Seen in 2 of 2 shots:** 1 (00:00.00), 2 (00:02.00)", whip)
        self.assertEqual(split_markdown(whip)[1], [])
        self.assertIn("Time freezes while the camera keeps moving.", section(text, "### Bullet Time"))
        self.assertIn("3 terms, 1 without a definition", proc.stdout)
        self.assertIn("No definition for: Whip Zoom.", proc.stdout)


class SharedTermTest(ExportDocsTest):
    """Several names of one taxonomy term (Dolly-In, also called Push-In and Track-In) in one video."""

    def tagged(self, *names, **glossary):
        """Shot 1 is tagged with the first name, shot 2 with the second, and so on."""
        return document(
            *(shot(i, i * 2 - 2, i * 2, [name, "Hard Cut"]) for i, name in enumerate(names, 1)),
            glossary={name.replace("_", "-"): text for name, text in glossary.items()},
        )

    def dolly(self, doc):
        return section(self.glossary(doc), "### Dolly-In").split("\n\n")

    def test_two_aliases_with_their_own_definitions_are_listed_apart(self):
        doc = self.tagged("Push-In", "Track-In", "push in", Push_In="Moves closer.", Track_In="Rolls on rails.")
        self.assertEqual(self.dolly(doc), [
            "**Also called:** Push-In, Track-In",
            "**Prompt keywords for Dolly-In, shared by the names below:**",
            "```text\nslow dolly-in, camera pushes forward\n```",
            "#### Push-In",
            "**What it is:** Moves closer.",
            "**Tagged in this video as:** push in",
            "**Seen in 2 of 3 shots:** 1 (00:00.00), 3 (00:04.00)",
            "#### Track-In",
            "**What it is:** Rolls on rails.",
            "**Seen in 1 of 3 shots:** 2 (00:02.00)",
        ])

    def test_korean_frame_of_names_listed_apart(self):
        doc = self.tagged("Push-In", "Track-In", Push_In="밀고 들어간다.", Track_In="레일로 다가간다.")
        self.assertEqual(self.dolly({**doc, "language": "ko"}), [
            "**다른 이름:** Push-In, Track-In",
            "**Dolly-In 공통 프롬프트 키워드:**",
            "```text\nslow dolly-in, camera pushes forward\n```",
            "#### Push-In",
            "**뜻:** 밀고 들어간다.",
            "**2개 샷 중 1개에 등장:** 샷 1 (00:00.00)",
            "#### Track-In",
            "**뜻:** 레일로 다가간다.",
            "**2개 샷 중 1개에 등장:** 샷 2 (00:02.00)",
        ])

    def test_a_definition_of_one_alias_is_not_lent_to_another(self):
        doc = {**self.tagged("Push-In", "Track-In", Push_In="밀고 들어간다."), "language": "ko"}
        proc = self.export(doc)
        text = self.read("glossary.md")
        self.assertIn("**뜻:** 밀고 들어간다.", section(text, "#### Push-In"))
        track = section(text, "#### Track-In")
        self.assertIn("**뜻:** The camera rolls toward the subject, pulling the viewer into the moment.", track)
        self.assertNotIn("밀고 들어간다.", track)
        self.assertIn("no ko entry in 'glossary': Track-In, Hard Cut\n", proc.stdout)

    def test_alias_and_canonical_name_both_used(self):
        apart = self.dolly(self.tagged("Push-In", "Dolly-In", Push_In="Moves closer.", Dolly_In="Rolls closer."))
        self.assertEqual(apart[3:], [
            "#### Push-In", "**What it is:** Moves closer.", "**Seen in 1 of 2 shots:** 1 (00:00.00)",
            "#### Dolly-In", "**What it is:** Rolls closer.", "**Seen in 1 of 2 shots:** 2 (00:02.00)",
        ])

    def test_names_that_share_a_definition_stay_together(self):
        together = [
            "**What it is:** Rolls closer.",
            "**Also called:** Push-In, Track-In",
            "**Tagged in this video as:** Push-In",
            "**Seen in 2 of 2 shots:** 1 (00:00.00), 2 (00:02.00)",
            "**Prompt keywords:**",
            "```text\nslow dolly-in, camera pushes forward\n```",
        ]
        for name, glossary in {
            "only the standard name is defined": {"Dolly_In": "Rolls closer."},
            "only a name no shot uses is defined": {"Track_In": "Rolls closer."},
            "both say the same": {"Dolly_In": "Rolls closer.", "Push_In": "Rolls closer. "},
        }.items():
            with self.subTest(name):
                self.assertEqual(self.dolly(self.tagged("Push-In", "Dolly-In", **glossary)), together)

    def test_no_definition_is_dropped_and_no_shot_is_lost(self):
        names = ["Dolly-In", "Push-In", "Track-In", "dolly in"]
        subsets = [[n for i, n in enumerate(names) if bits >> i & 1] for bits in range(16)]
        for used in subsets[1:]:
            for defined in subsets:
                with self.subTest(used=used, defined=defined):
                    glossary = {name: f"Meaning {i}." for i, name in enumerate(defined)}
                    body = "\n\n".join(self.dolly({**self.tagged(*used), "glossary": glossary}))
                    for text in glossary.values():
                        self.assertEqual(body.count(text), 1)
                    places = re.findall(r"^\*\*Seen in .*:\*\* (.*)$", body, re.M)
                    self.assertEqual(
                        sorted(place.split(" ")[0] for line in places for place in line.split(", ")),
                        [str(i) for i in range(1, len(used) + 1)],
                    )

    def test_definitions_of_terms_no_shot_uses_are_reported(self):
        proc = self.export(self.tagged("Push-In", Push_In="Moves closer.", CU="Fills the frame.", Orbit="Circles."))
        self.assertNotRegex(self.read("glossary.md"), "Fills the frame|Circles")
        self.assertIn("Left out of glossary.md, no shot is tagged with: CU, Orbit\n", proc.stdout)
        self.assertNotIn("Left out", self.export(self.tagged("Push-In", Push_In="Moves closer.")).stdout)


class PromptsTest(ExportDocsTest):
    def test_one_section_per_shot_then_the_whole_sequence(self):
        text = self.prompts(document(
            shot(1, 0, 2, ["Low Angle", "Dolly-In"], "The hero looks huge.", "low-angle dolly-in, 35mm"),
            shot(2, 2, 2.4, ["Close-Up", "Hard Cut"], "A jolt.", "close-up, sweat on skin"),
        ))
        self.assertEqual(headings(text), [
            "# Prompt pack",
            "## Shot 1 · 00:00.00 – 00:02.00 · 2.00s",
            "## Shot 2 · 00:02.00 – 00:02.40 · 0.40s · Fast cut",
            "## Whole sequence",
        ])
        first = section(text, "## Shot 1 · 00:00.00 – 00:02.00 · 2.00s")
        self.assertIn("**Tags:** Low Angle · Dolly-In", first)
        self.assertIn("**Why it works:** The hero looks huge.", first)
        self.assertEqual(split_markdown(text)[1], [
            "low-angle dolly-in, 35mm",
            "close-up, sweat on skin",
            "Shot 1 (00:00.00-00:02.00, 2.00s): low-angle dolly-in, 35mm\n"
            "Shot 2 (00:02.00-00:02.40, 0.40s, fast cut): close-up, sweat on skin",
        ])

    def test_playback_order_when_annotations_are_out_of_order(self):
        doc = document(
            shot(3, 4, 6, ["Hard Cut", "Close-Up"], prompt="third"),
            shot(1, 0, 2, ["Hard Cut", "Low Angle"], prompt="first"),
            shot(2, 2, 4, ["Hard Cut", "Dolly-In"], prompt="second"),
        )
        blocks = split_markdown(self.prompts(doc))[1]
        self.assertEqual(blocks[:3], ["first", "second", "third"])
        self.assertEqual([line.rsplit(": ", 1)[1] for line in blocks[3].split("\n")], ["first", "second", "third"])
        self.assertIn(
            "**Seen in 3 of 3 shots:** 1 (00:00.00), 2 (00:02.00), 3 (00:04.00)",
            section(self.read("glossary.md"), "### Hard Cut"),
        )

    def test_fast_cut_limit(self):
        cards = build_cards(document(
            shot(1, 9.0, 10.2, ["Hard Cut", "Close-Up"]),  # 1.1999999999999993 in floating point
            shot(2, 11.0, 12.167, ["Hard Cut", "Close-Up"]),
            shot(3, 13.0, 14.3, ["Hard Cut", "Close-Up"]),
        ))
        self.assertEqual([is_fast_cut(card) for card in cards], [False, True, False])

    def test_near_limit_fast_cut_does_not_read_as_the_limit(self):
        text = self.prompts(document(shot(1, 0, 1.167, ["Hard Cut", "Close-Up"])))
        self.assertIn("## Shot 1 · 00:00.00 – 00:01.17 · 1.17s · Fast cut", headings(text))

    def test_no_fast_cut_advice_without_fast_cuts(self):
        text = self.prompts(document(shot(1, 0, 3, ["Hard Cut", "Close-Up"])))
        self.assertIn("**Fast cuts:** 0", text)
        self.assertNotIn("A fast cut is", text)

    def test_shots_are_numbered_as_on_the_hud_when_some_are_skipped(self):
        doc = document(
            shot(2, 2, 4, ["Hard Cut", "Close-Up"]),
            shot(7, 12, 14, ["Hard Cut", "Low Angle"]),
        )
        self.assertEqual([card.shot_label for card in build_cards(doc)], ["SHOT 02", "SHOT 07"])
        prompts = self.prompts(doc)
        self.assertEqual(headings(prompts)[1:3], [
            "## Shot 2 · 00:02.00 – 00:04.00 · 2.00s", "## Shot 7 · 00:12.00 – 00:14.00 · 2.00s",
        ])
        sequence = split_markdown(prompts)[1][-1].split("\n")
        self.assertEqual([line.split(" (")[0] for line in sequence], ["Shot 2", "Shot 7"])
        self.assertIn("**Seen in 2 of 2 shots:** 2 (00:02.00), 7 (00:12.00)", self.read("glossary.md"))

    def test_hours_appear_in_every_timecode_of_a_long_video(self):
        doc = document(
            shot(1, 0, 3599, ["Hard Cut", "Close-Up"]),
            shot(2, 3599, 3723.4, ["Hard Cut", "Low Angle"]),
        )
        self.assertIn("## Shot 1 · 0:00:00.00 – 0:59:59.00 · 3599.00s", headings(self.prompts(doc)))
        self.assertIn("1 (0:00:00.00), 2 (0:59:59.00)", self.read("glossary.md"))


class LanguageTest(ExportDocsTest):
    """Every fixed label and sentence appears in this document at least once."""

    ENGLISH = document(
        shot(1, 0, 2, ["Low Angle", "dolly in"], "The hero looks huge.", "low-angle dolly-in, 35mm"),
        shot(2, 2, 2.4, ["Close-Up", "Whip Zoom"], "A jolt.", "close-up, sweat on skin"),
        title="Night Harbor", glossary={"Low Angle": "Seen from below."},
    )
    KOREAN = document(
        shot(1, 0, 2, ["Low Angle", "dolly in"], "주인공이 거대해 보인다.", "low-angle dolly-in, 35mm"),
        shot(2, 2, 2.4, ["Close-Up", "Whip Zoom"], "깜짝 놀라게 한다.", "close-up, sweat on skin"),
        language="ko", title="밤의 항구",
        glossary={"Low Angle": "올려다보는 구도.", "Close-Up": "얼굴을 꽉 채운 샷.", "Dolly-In": "다가가는 움직임."},
    )

    def both(self, doc, **fields):
        self.export({**doc, **fields})
        return self.read("glossary.md"), self.read("prompts.md")

    def test_english_output_is_pinned(self):
        self.maxDiff = None
        self.have_videos("annotated.mp4")
        glossary, prompts = self.both(self.ENGLISH)
        self.assertEqual(glossary, PINNED_GLOSSARY)
        self.assertEqual(prompts, PINNED_PROMPTS)

    def test_english_counts_one_shot_in_the_singular(self):
        self.assertIn("**Seen in 1 of 1 shot:** 1 (00:00.00)\n", self.glossary(document(self.ENGLISH["shots"][0])))

    def test_korean_frame(self):
        glossary, prompts = self.both(self.KOREAN)
        self.assertEqual(headings(glossary), [
            "# 용어집: 밤의 항구",
            "## 샷 사이즈(Shot Size)", "### Close-Up",
            "## 구도(Composition)", "### Low Angle",
            "## 카메라 움직임(Camera Movement)", "### Dolly-In",
            "## 기타", "### Whip Zoom",
        ])
        self.assertEqual(section(glossary, "### Dolly-In").split("\n\n"), [
            "**뜻:** 다가가는 움직임.",
            "**다른 이름:** Push-In, Track-In",
            "**이 영상에서 쓴 이름:** dolly in",
            "**2개 샷 중 1개에 등장:** 샷 1 (00:00.00)",
            "**프롬프트 키워드:**",
            "```text\nslow dolly-in, camera pushes forward\n```",
        ])
        self.assertIn("뜻풀이가 없습니다", section(glossary, "### Whip Zoom"))
        self.assertEqual(headings(prompts), [
            "# 프롬프트 모음: 밤의 항구",
            "## 샷 1 · 00:00.00 – 00:02.00 · 2.00초",
            "## 샷 2 · 00:02.00 – 00:02.40 · 0.40초 · 빠른 컷",
            "## 전체 샷 목록",
        ])
        self.assertEqual(section(prompts, "## 샷 2 · 00:02.00 – 00:02.40 · 0.40초 · 빠른 컷").split("\n\n"), [
            "**태그:** Close-Up · Whip Zoom",
            "**연출 의도:** 깜짝 놀라게 한다.",
            "```text\nclose-up, sweat on skin\n```",
        ])

    def test_every_section_of_the_bundled_taxonomy_has_a_korean_heading(self):
        by_section = {}
        for term in load_taxonomy().terms:
            by_section.setdefault(term.category, []).append(term.name)
        doc = document(
            *(shot(i, i, i + 1, names[:2], "설명") for i, names in enumerate(by_section.values(), 1)), language="ko"
        )
        self.export(doc, taxonomy=TAXONOMY_PATH)
        found = [h for h in headings(self.read("glossary.md")) if h.startswith("## ")]
        self.assertEqual(len(found), len(by_section))
        for heading, name in zip(found, by_section):
            self.assertRegex(heading, r"^## [가-힣 ]+\(%s\)$" % re.escape(name))

    def test_a_section_only_a_custom_taxonomy_has_stays_as_written(self):
        custom = self.dir / "custom.md"
        custom.write_text(
            MINI.read_text(encoding="utf-8").replace("## Editing", "## Cuts & <Joins>"), encoding="utf-8"
        )
        self.export(document(shot(1, 0, 2, ["Hard Cut", "Close-Up"], "설명"), language="ko"), taxonomy=custom)
        self.assertEqual(headings(self.read("glossary.md"))[1::2], ["## 샷 사이즈(Shot Size)", r"## Cuts & \<Joins\>"])

    def test_documents_name_the_videos_that_exist(self):
        cases = [
            ([], None, None),
            (["annotated.mp4"], "in `annotated.mp4`", " `annotated.mp4` 화면"),
            (["study.mp4"], "in `study.mp4`", " `study.mp4` 화면"),
            (["annotated.mp4", "study.mp4"], "in `annotated.mp4` and `study.mp4`", " `annotated.mp4`와 `study.mp4` 화면"),
        ]
        for present, english, korean in cases:
            self.have_videos(*present)
            for doc, phrase in ((self.ENGLISH, english), (self.KOREAN, korean)):
                for text in self.both(doc):
                    with self.subTest(present=present, document=text.split("\n")[0]):
                        self.assertEqual(re.findall(r"\w+\.mp4", text), present)
                        self.assertIn(phrase or "", text)
                        self.assertNotRegex(text, r"[{}]|  | \n")

    def test_videos_are_looked_up_beside_the_annotations(self):
        out = self.dir / "docs"
        out.mkdir()
        (out / "study.mp4").touch()
        self.have_videos("annotated.mp4")
        self.export(self.ENGLISH, "-o", out)
        for name in ("glossary.md", "prompts.md"):
            self.assertEqual(re.findall(r"\w+\.mp4", self.read(name, out)), ["annotated.mp4"])

    def test_korean_documents_keep_no_english_beyond_terms_and_prompts(self):
        technique = {name for t in load_taxonomy(MINI).terms for name in (t.name, t.category, *t.aliases)}
        technique |= {tag for entry in self.KOREAN["shots"] for tag in entry["tags"]}
        for text in self.both(self.KOREAN):
            prose = re.sub(r"`[^`]*`", "", "\n".join(split_markdown(text)[0]))
            for name in sorted(technique, key=len, reverse=True):
                prose = prose.replace(name, "")
            self.assertLessEqual(set(re.findall(r"[A-Za-z]+", prose)), {"AI", "shotnote"})

    def test_prompt_text_is_the_same_in_every_language(self):
        english, korean = (split_markdown(self.both(doc)[1])[1] for doc in (self.ENGLISH, self.KOREAN))
        self.assertEqual(korean, english)

    def test_regional_korean_uses_the_korean_frame(self):
        korean = self.both(self.KOREAN)
        for language in ("ko-KR", "KO"):
            with self.subTest(language):
                self.assertEqual(self.both(self.KOREAN, language=language), korean)

    def test_other_languages_fall_back_to_the_english_frame(self):
        english = self.both(self.ENGLISH)
        japanese = self.both(self.ENGLISH, language="ja")
        self.assertEqual(japanese, tuple(text.replace(" in:** en\n", " in:** ja\n") for text in english))

    def test_links_reach_a_heading(self):
        for doc in (self.ENGLISH, self.KOREAN):
            with self.subTest(language=doc["language"]):
                prompts = self.both(doc)[1]
                anchors = {h.lstrip("# ").lower().replace(" ", "-") for h in headings(prompts)}
                targets = re.findall(r"\]\(#([^)]*)\)", prompts)
                self.assertTrue(targets)
                self.assertLessEqual(set(targets), anchors)


class HostileTextTest(ExportDocsTest):
    TEXT = r"""a | b `code` *bold* __under__ # hash <b>html</b> [x](y) ![i](j) 3~5 ~~no~~ $x$ &lt; R&D {0} {text} C:\new\*"""

    def test_text_renders_as_written(self):
        doc = document(
            shot(1, 0, 2, ["Close-Up", "Hard Cut"], self.TEXT),
            title=self.TEXT, glossary={"Close-Up": self.TEXT},
        )
        glossary, prompts = self.glossary(doc), self.read("prompts.md")
        lines = {
            "title": headings(glossary)[0].removeprefix("# Glossary: "),
            "prompts title": headings(prompts)[0].removeprefix("# Prompt pack: "),
            "definition": re.search(r"^\*\*What it is:\*\* (a .*)$", glossary, re.M).group(1),
            "explanation": re.search(r"^\*\*Why it works:\*\* (.*)$", prompts, re.M).group(1),
        }
        for where, line in lines.items():
            with self.subTest(where):
                self.assertEqual(rendered(line), self.TEXT)
                live = re.sub(r"\\[!-/:-@\[-`{-~]", "", line)
                self.assertNotRegex(live, r"[\\`*_\[\]<>|#~$]|&\w+;")

    def test_backticks_in_prompts_do_not_close_the_fence(self):
        nasty = ["```", "neon ``` alley, ````wide````", "# not a heading, | pipe |", "~~~ <!-- x -->", "{0} {keywords}"]
        text = self.prompts(document(*(
            shot(i + 1, i * 2, i * 2 + 2, ["Hard Cut", "Close-Up"], prompt=prompt) for i, prompt in enumerate(nasty)
        )))
        blocks = split_markdown(text)[1]
        self.assertEqual(blocks[:-1], nasty)
        self.assertEqual([line.split(": ", 1)[1] for line in blocks[-1].split("\n")], nasty)
        self.assertEqual(len(headings(text)), len(nasty) + 2)

    def test_line_breaks_cannot_start_a_new_block(self):
        doc = document(shot(1, 0, 2, ["Close-Up", "Hard Cut"]), title="Night\n\n# one\r## two\u2028- three\n")
        self.assertEqual(self.glossary(doc).split("\n")[:2], [r"# Glossary: Night \# one \#\# two - three", ""])
        self.assertEqual(self.read("prompts.md").split("\n")[0], r"# Prompt pack: Night \# one \#\# two - three")

    def test_half_an_emoji_does_not_crash(self):
        text = self.prompts(document(shot(1, 0, 2, ["Close-Up", "Hard Cut"]), title="Night \ud83d"))
        self.assertEqual(headings(text)[0], "# Prompt pack: Night ?")


class CommandTest(ExportDocsTest):
    GOOD = document(
        shot(1, 0, 2, ["Low Angle", "Dolly-In"], "로우 앵글(Low Angle)로 올려다본다."),
        shot(2, 2, 2.5, ["Close-Up", "Hard Cut"], "갑자기 다가가 놀라게 한다."),
        language="ko", title="밤의 항구",
    )

    def test_writes_next_to_the_annotations_and_reports(self):
        proc = self.export(self.GOOD)
        for name, title in (("glossary.md", "# 용어집: 밤의 항구\n"), ("prompts.md", "# 프롬프트 모음: 밤의 항구\n")):
            text = self.read(name)
            self.assertTrue(text.startswith(title))
            self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))
        self.assertIn("4 terms, 0 without a definition", proc.stdout)
        self.assertIn("2 shots, 1 fast cut\n", proc.stdout)
        self.assertEqual(proc.stdout.splitlines()[-1], f"Output folder: {self.dir}")

    def test_outdir_is_created_and_reruns_are_byte_identical(self):
        source = self.save(self.GOOD)
        first, second = self.dir / "a" / "nested", self.dir / "b"
        for seed, folder in enumerate((first, second, second)):
            proc = helpers.run_script(
                "export_docs.py", source, "--taxonomy", MINI, "-o", folder, env={"PYTHONHASHSEED": str(seed)}
            )
            self.assertEqual(proc.stdout.splitlines()[-1], f"Output folder: {folder}")
        for name in ("glossary.md", "prompts.md"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
            self.assertFalse((self.dir / name).exists())

    def test_invalid_annotations_exit_1_and_write_nothing(self):
        bad = document(shot(1, 0, 2, ["Close-Up"]), shot(2, 2, 4, ["Close-Up", "Hard Cut"], prompt="클로즈업"))
        proc = helpers.run_script(
            "export_docs.py", self.save(bad), "--taxonomy", MINI, "-o", self.dir / "out", check=False
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("error: shot 1 (shots[0].tags): expected 2 or 3 tags, got 1", proc.stdout)
        self.assertIn("error: shot 2 (shots[1].prompt_keywords):", proc.stdout)
        self.assertFalse((self.dir / "out").exists())
        self.assertEqual([p.name for p in self.dir.iterdir()], ["annotations.json"])

    def test_file_problems_exit_2_with_a_message(self):
        broken = self.dir / "broken.json"
        broken.write_text("{", encoding="utf-8")
        binary = self.dir / "video.mp4"
        binary.write_bytes(b"\x00\x00\x00\x20ftypisom\xff\xfe\x80")
        good = self.dir / "good.json"
        good.write_text(json.dumps(self.GOOD), encoding="utf-8")
        cases = {
            "missing annotations": ([self.dir / "none.json"], "cannot read"),
            "not JSON": ([broken], "is not valid JSON"),
            "not text": ([binary], str(binary)),
            "missing taxonomy": ([good, "--taxonomy", self.dir / "none.md"], "cannot read taxonomy"),
            "outdir is a file": ([good, "--taxonomy", MINI, "-o", broken], "cannot write"),
        }
        for name, (args, message) in cases.items():
            with self.subTest(name):
                proc = helpers.run_script("export_docs.py", *args, check=False)
                self.assertEqual(proc.returncode, 2)
                self.assertRegex(proc.stderr, r"\Aerror: ")
                self.assertIn(message, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)


# The English documents beside an annotated.mp4. A wording change has to be made here too, on purpose.
PINNED_GLOSSARY = """\
# Glossary: Night Harbor

The filming and editing techniques this video uses, grouped by what they control. Shot numbers and timecodes match the HUD in `annotated.mp4`, so you can jump to a shot and see the technique at work.

**Terms:** 4 · **Shots:** 2 · **Definitions in:** en

## Shot Size

### Close-Up

**What it is:** Fills the frame with a face or object, so small emotions read clearly.

**Also called:** CU

**Seen in 1 of 2 shots:** 2 (00:02.00)

**Prompt keywords:**

```text
close-up, face fills frame
```

## Composition

### Low Angle

**What it is:** Seen from below.

**Also called:** Worm's-Eye View

**Seen in 1 of 2 shots:** 1 (00:00.00)

**Prompt keywords:**

```text
low-angle shot, looking up
```

## Camera Movement

### Dolly-In

**What it is:** The camera rolls toward the subject, pulling the viewer into the moment.

**Also called:** Push-In, Track-In

**Tagged in this video as:** dolly in

**Seen in 1 of 2 shots:** 1 (00:00.00)

**Prompt keywords:**

```text
slow dolly-in, camera pushes forward
```

## Other

Tags outside the shotnote taxonomy, so they have no standard prompt keywords.

### Whip Zoom

**What it is:** *No definition. The taxonomy does not list this tag and `annotations.json` has no `glossary` entry for it.*

**Seen in 1 of 2 shots:** 2 (00:02.00)
"""

PINNED_PROMPTS = """\
# Prompt pack: Night Harbor

One prompt per shot, in playback order, for rebuilding this video segment by segment with an AI video model. Shot numbers and timecodes match the HUD in `annotated.mp4`. The [whole sequence](#whole-sequence) is at the end as a single shot list.

**Shots:** 2 · **Fast cuts:** 1 · **Explanations in:** en

A fast cut is a shot shorter than 1.2 s. Video models usually make longer clips than that, so generate a longer one and trim it to the duration shown.

## Shot 1 · 00:00.00 – 00:02.00 · 2.00s

**Tags:** Low Angle · dolly in

**Why it works:** The hero looks huge.

```text
low-angle dolly-in, 35mm
```

## Shot 2 · 00:02.00 – 00:02.40 · 0.40s · Fast cut

**Tags:** Close-Up · Whip Zoom

**Why it works:** A jolt.

```text
close-up, sweat on skin
```

## Whole sequence

Every shot in order with its timecode and duration, for models that take a multi-shot prompt.

```text
Shot 1 (00:00.00-00:02.00, 2.00s): low-angle dolly-in, 35mm
Shot 2 (00:02.00-00:02.40, 0.40s, fast cut): close-up, sweat on skin
```
"""


if __name__ == "__main__":
    unittest.main()
