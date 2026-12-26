# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
from rhythm_evidence import inspect_rhythm_evidence


def note(duration, staff=4, measure=28):
    return {
        "staff": staff,
        "measure": measure,
        "pitch": "E4",
        "duration": duration,
        "stem_id": [100, 200, 3, 72, "down"],
    }


def test_conflicting_shared_stem():
    notes = [note("1/16"), note("1/2")]
    result, conflicts = inspect_rhythm_evidence(notes)

    assert len(conflicts) == 1
    assert len(result) == 2
    assert result[0]["duration"] == "1/16"
    assert result[1]["duration"] == "1/2"
    assert all(n["rhythm_review_required"] for n in result)
    assert "rhythm_review_required" not in notes[0]


def test_consistent_chord():
    result, conflicts = inspect_rhythm_evidence(
        [note("1/4"), note("1/4")]
    )
    assert not conflicts


def test_separate_staffs():
    result, conflicts = inspect_rhythm_evidence(
        [note("1/16", staff=4), note("1/2", staff=5)]
    )
    assert not conflicts


def test_separate_measures():
    result, conflicts = inspect_rhythm_evidence(
        [note("1/16", measure=28), note("1/2", measure=29)]
    )
    assert not conflicts


def test_unknown_duration():
    result, conflicts = inspect_rhythm_evidence(
        [note("Unklar"), note("1/4")]
    )
    assert len(conflicts) == 1
    assert result[0]["duration"] == "Unklar"


def test_confirmed_content_preserved():
    notes = [note("1/16"), note("1/2")]
    notes[0]["confirmed"] = True
    notes[0]["lyrics"] = "Wir"

    result, conflicts = inspect_rhythm_evidence(notes)

    assert result[0]["confirmed"] is True
    assert result[0]["lyrics"] == "Wir"
    assert result[0]["duration"] == "1/16"
