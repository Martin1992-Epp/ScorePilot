# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
from candidate_deduplication import (
    inspect_candidates,
    deduplicate_exact,
)


def note(**changes):
    result = {
        "x": 100,
        "y": 200,
        "staff": 1,
        "measure": 4,
        "pitch": "D4",
        "voice": "Tenor",
        "duration": "1/2",
        "stem_id": [110, 150, 3, 50, "up"],
    }
    result.update(changes)
    return result


def test_exact_duplicate():
    result, removed = deduplicate_exact(
        [note(), note()]
    )
    assert len(result) == 1
    assert removed == {2: 1}


def test_different_voices_preserved():
    notes = [note(), note(voice="Bass")]
    result, removed = deduplicate_exact(notes)
    assert result == notes
    assert not removed


def test_different_durations_preserved():
    notes = [note(), note(duration="1/4")]
    result, removed = deduplicate_exact(notes)
    assert result == notes
    assert not removed


def test_different_stems_preserved():
    notes = [
        note(),
        note(stem_id=[90, 200, 3, 50, "down"])
    ]
    result, removed = deduplicate_exact(notes)
    assert result == notes
    assert not removed


def test_confirmed_candidates_preserved():
    notes = [note(), note()]
    result, removed = deduplicate_exact(
        notes, protected_ids=[2]
    )
    assert result == notes
    assert not removed


def test_unknown_duration_preserved():
    notes = [
        note(duration="Unklar"),
        note(duration="Unklar")
    ]
    result, removed = deduplicate_exact(notes)
    assert result == notes
    assert not removed


def test_geometric_conflict():
    notes = [
        note(),
        note(x=102, duration="1/4")
    ]
    conflicts = inspect_candidates(notes)
    assert len(conflicts) == 1
    assert conflicts[0]["review_required"]


def test_separate_positions():
    assert not inspect_candidates(
        [note(), note(x=150)]
    )


def test_separate_staves():
    assert not inspect_candidates(
        [note(), note(staff=2)]
    )


def test_source_unchanged():
    notes = [note(), note()]
    result, removed = deduplicate_exact(notes)
    result[0]["pitch"] = "E4"
    assert notes[0]["pitch"] == "D4"
