# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Regression tests for MusicXML lyric export."""

from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from musicxml_export import (
    export_musicxml,
    MusicXMLExportError,
)


def make_note(step="C"):
    return {
        "type": "note",
        "duration": "quarter",
        "pitch": {
            "step": step,
            "octave": 4,
        },
    }


def make_score():
    return {
        "title": "Liedtext-Test",
        "time_signature": {
            "beats": 4,
            "beat_type": 4,
        },
        "measures": [{
            "number": 1,
            "voices": [[
                make_note("C"),
                make_note("D"),
                make_note("E"),
                make_note("F"),
            ]],
        }],
    }


def notes(score):
    return score["measures"][0]["voices"][0]


def lyric(text="Nie", number=1, syllabic="single"):
    return {
        "text": text,
        "number": number,
        "syllabic": syllabic,
        "review_required": False,
    }


def render(score):
    return ET.fromstring(export_musicxml(score))


def test_single_word():
    score = make_score()
    notes(score)[0]["lyrics"] = [lyric()]
    root = render(score)

    item = root.find(".//note/lyric")

    assert item is not None
    assert item.get("number") == "1"
    assert item.findtext("text") == "Nie"
    assert item.findtext("syllabic") == "single"


def test_syllable_sequence():
    score = make_score()

    for note, text, kind in zip(
        notes(score),
        ["ver", "las", "sen", "wir"],
        ["begin", "middle", "end", "single"],
    ):
        note["lyrics"] = [lyric(text, 1, kind)]

    root = render(score)
    items = root.findall(".//lyric")

    assert [i.findtext("text") for i in items] == [
        "ver", "las", "sen", "wir"
    ]

    assert [i.findtext("syllabic") for i in items] == [
        "begin", "middle", "end", "single"
    ]


def test_multiple_verses():
    score = make_score()

    notes(score)[0]["lyrics"] = [
        lyric("Nie", 1),
        lyric("Wir", 2),
    ]

    items = render(score).findall(".//lyric")

    assert len(items) == 2
    assert [i.get("number") for i in items] == ["1", "2"]


def test_german_characters():
    score = make_score()
    notes(score)[0]["lyrics"] = [
        lyric("Grüße, schön!")
    ]

    assert render(score).findtext(
        ".//lyric/text"
    ) == "Grüße, schön!"


def test_xml_escaping():
    score = make_score()
    notes(score)[0]["lyrics"] = [
        lyric("A & B < C > D")
    ]

    xml = export_musicxml(score)

    assert "&amp;" in xml
    assert "&lt;" in xml

    assert ET.fromstring(xml).findtext(
        ".//lyric/text"
    ) == "A & B < C > D"


def test_no_lyrics():
    assert render(make_score()).findall(
        ".//lyric"
    ) == []


def test_empty_lyrics_list():
    score = make_score()
    notes(score)[0]["lyrics"] = []

    assert render(score).findall(".//lyric") == []


def test_rest_rejects_lyrics():
    score = make_score()

    notes(score)[0] = {
        "type": "rest",
        "duration": "quarter",
        "lyrics": [lyric()],
    }

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_duplicate_verse_rejected():
    score = make_score()

    notes(score)[0]["lyrics"] = [
        lyric("Nie", 1),
        lyric("Wir", 1),
    ]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize("number", [0, -1, "1", True, 1.5])
def test_invalid_verse_number(number):
    score = make_score()
    notes(score)[0]["lyrics"] = [
        lyric(number=number)
    ]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize("kind", ["unknown", "", None])
def test_invalid_syllabic(kind):
    score = make_score()
    notes(score)[0]["lyrics"] = [
        lyric(syllabic=kind)
    ]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize("text", ["", "   ", None, 123, "\x00"])
def test_invalid_text(text):
    score = make_score()
    notes(score)[0]["lyrics"] = [lyric(text)]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_unreviewed_lyrics_rejected():
    score = make_score()
    item = lyric()
    item["review_required"] = True
    notes(score)[0]["lyrics"] = [item]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize("value", [None, {}, "Nie", [123]])
def test_invalid_lyrics_structure(value):
    score = make_score()
    notes(score)[0]["lyrics"] = value

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_input_unchanged():
    score = make_score()
    notes(score)[0]["lyrics"] = [lyric()]
    original = deepcopy(score)

    export_musicxml(score)

    assert score == original


def test_music_unchanged_by_lyrics():
    score = make_score()
    original = render(score)

    notes(score)[0]["lyrics"] = [lyric()]
    modified = render(score)

    for note in modified.findall(".//note"):
        for item in note.findall("lyric"):
            note.remove(item)

    # Normalize formatting without changing musical content.
    ET.indent(original, space="  ")
    ET.indent(modified, space="  ")

    assert ET.tostring(original) == ET.tostring(modified)


def test_lyrics_only_on_selected_voice():
    score = make_score()

    score["measures"][0]["voices"].append(
        deepcopy(notes(score))
    )

    notes(score)[0]["lyrics"] = [lyric()]

    root = render(score)

    for note in root.findall(".//note"):
        if note.find("lyric") is not None:
            assert note.findtext("voice") == "1"

    assert len(root.findall(".//lyric")) == 1
