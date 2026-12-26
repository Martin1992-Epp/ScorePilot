# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Tests for explicit multi-staff MusicXML export."""

from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from musicxml_export import (
    export_musicxml,
    MusicXMLExportError,
)


def note(step, octave, alter=0):
    return {
        "type": "note",
        "duration": "quarter",
        "pitch": {
            "step": step,
            "octave": octave,
            "alter": alter,
        },
    }


def make_score():
    voices = [
        [note("D", 4) for _ in range(4)],
        [
            note("F", 3, 1),
            note("G", 3, 1),
            note("A", 3),
            note("B", 3),
        ],
        [
            note("F", 3, 1),
            note("G", 3, 1),
            note("F", 3, 1),
            note("F", 3, 1),
        ],
        [note("B", 2) for _ in range(4)],
    ]

    for event, text, kind in zip(
        voices[0],
        ["Wir", "ver", "trau", "en"],
        ["single", "begin", "middle", "end"],
    ):
        event["lyrics"] = [{
            "text": text,
            "number": 1,
            "syllabic": kind,
            "review_required": False,
        }]

    return {
        "title": "Mehrstimmiger Liedtexttest",
        "time_signature": {
            "beats": 4,
            "beat_type": 4,
        },
        "staves": 2,
        "key_fifths": 3,
        "clefs": [
            {
                "sign": "G",
                "line": 2,
                "octave_change": -1,
            },
            {
                "sign": "F",
                "line": 4,
            },
        ],
        "measures": [{
            "number": 1,
            "voice_staves": [1, 1, 2, 2],
            "voices": voices,
        }],
    }


def render(score=None):
    if score is None:
        score = make_score()

    return ET.fromstring(export_musicxml(score))


def test_two_staves():
    assert render().findtext(
        ".//attributes/staves"
    ) == "2"


def test_sixteen_notes():
    assert len(render().findall(".//note")) == 16


def test_four_voices():
    assert [
        n.text for n in render().findall(".//note/voice")
    ] == ["1"] * 4 + ["2"] * 4 + ["3"] * 4 + ["4"] * 4


def test_staff_mapping():
    assert [
        n.text for n in render().findall(".//note/staff")
    ] == ["1"] * 8 + ["2"] * 8


def test_clefs():
    clefs = render().findall(".//attributes/clef")

    assert len(clefs) == 2

    assert clefs[0].get("number") == "1"
    assert clefs[0].findtext("sign") == "G"
    assert clefs[0].findtext("line") == "2"

    assert clefs[1].get("number") == "2"
    assert clefs[1].findtext("sign") == "F"
    assert clefs[1].findtext("line") == "4"


def test_octave_clef():
    assert render().findtext(
        ".//clef/clef-octave-change"
    ) == "-1"


def test_key_signature():
    assert render().findtext(
        ".//key/fifths"
    ) == "3"


def test_exact_pitches():
    expected = [
        ("D", 4, 0),
        ("D", 4, 0),
        ("D", 4, 0),
        ("D", 4, 0),
        ("F", 3, 1),
        ("G", 3, 1),
        ("A", 3, 0),
        ("B", 3, 0),
        ("F", 3, 1),
        ("G", 3, 1),
        ("F", 3, 1),
        ("F", 3, 1),
        ("B", 2, 0),
        ("B", 2, 0),
        ("B", 2, 0),
        ("B", 2, 0),
    ]

    actual = [
        (
            p.findtext("step"),
            int(p.findtext("octave")),
            int(p.findtext("alter", "0")),
        )
        for p in render().findall(".//note/pitch")
    ]

    assert actual == expected


def test_quarter_notes():
    root = render()

    assert all(
        n.findtext("type") == "quarter"
        and n.findtext("duration") == "8"
        for n in root.findall(".//note")
    )


def test_backup_duration():
    backups = render().findall(".//backup")

    assert len(backups) == 3

    assert all(
        b.findtext("duration") == "32"
        for b in backups
    )


def test_voice_duration_and_onsets():
    measure = render().find(".//measure")
    cursor = 0
    onsets = {}

    for element in measure:
        if element.tag == "backup":
            cursor -= int(element.findtext("duration"))

        elif element.tag == "note":
            voice = element.findtext("voice")

            onsets.setdefault(voice, []).append(cursor)

            cursor += int(element.findtext("duration"))

    assert cursor == 32

    assert onsets == {
        "1": [0, 8, 16, 24],
        "2": [0, 8, 16, 24],
        "3": [0, 8, 16, 24],
        "4": [0, 8, 16, 24],
    }


def test_lyrics_without_duplicates():
    root = render()
    lyrics = root.findall(".//lyric")

    assert len(lyrics) == 4

    assert [
        item.findtext("text") for item in lyrics
    ] == ["Wir", "ver", "trau", "en"]

    for n in root.findall(".//note"):
        if n.find("lyric") is not None:
            assert n.findtext("voice") == "1"
            assert n.findtext("staff") == "1"


def test_syllabic_sequence():
    assert [
        item.findtext("syllabic")
        for item in render().findall(".//lyric")
    ] == ["single", "begin", "middle", "end"]


def test_input_unchanged():
    score = make_score()
    original = deepcopy(score)

    export_musicxml(score)

    assert score == original


@pytest.mark.parametrize(
    "value",
    [0, -1, 17, True, "2", None],
)
def test_invalid_staff_count(value):
    score = make_score()
    score["staves"] = value

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize(
    "mapping",
    [
        [],
        [1, 1, 2],
        [1, 1, 2, 3],
        [1, 1, 1, 1],
        [True, 1, 2, 2],
        ["1", 1, 2, 2],
        None,
    ],
)
def test_invalid_staff_mapping(mapping):
    score = make_score()
    score["measures"][0]["voice_staves"] = mapping

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize(
    "value",
    [-8, 8, True, "3", None],
)
def test_invalid_key_signature(value):
    score = make_score()
    score["key_fifths"] = value

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


@pytest.mark.parametrize(
    "clef",
    [
        {"sign": "X", "line": 2},
        {"sign": "G", "line": 0},
        {"sign": "F", "line": 6},
        {"sign": "G", "line": True},
        {"sign": "G", "line": 2, "octave_change": 3},
    ],
)
def test_invalid_clef(clef):
    score = make_score()
    score["clefs"][0] = clef

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_missing_clef():
    score = make_score()
    score["clefs"].pop()

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_missing_mapping():
    score = make_score()
    del score["measures"][0]["voice_staves"]

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_incomplete_voice():
    score = make_score()
    score["measures"][0]["voices"][2].pop()

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_changing_staff_mapping():
    score = make_score()

    second = deepcopy(score["measures"][0])
    second["number"] = 2
    second["voice_staves"] = [2, 2, 1, 1]

    score["measures"].append(second)

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)


def test_two_measures():
    score = make_score()

    second = deepcopy(score["measures"][0])
    second["number"] = 2

    score["measures"].append(second)

    root = render(score)

    assert len(root.findall(".//measure")) == 2
    assert len(root.findall(".//note")) == 32
    assert len(root.findall(".//backup")) == 6
    assert len(root.findall(".//attributes")) == 1


def test_unreviewed_lyrics_rejected():
    score = make_score()

    score["measures"][0]["voices"][0][0]["lyrics"][0][
        "review_required"
    ] = True

    with pytest.raises(MusicXMLExportError):
        export_musicxml(score)
