# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
import copy
import re
from fractions import Fraction

DURATIONS = {
    "1/1": ("whole", Fraction(4)),
    "1/2": ("half", Fraction(2)),
    "1/4": ("quarter", Fraction(1)),
    "1/8": ("eighth", Fraction(1, 2)),
    "1/16": ("16th", Fraction(1, 4)),
    "1/32": ("32nd", Fraction(1, 8)),
}

VOICE_INDEX = {
    (6, "Tenor"): 0,
    (6, "Bass"): 1,
    (7, "Sopran"): 2,
    (7, "Alt"): 3,
}

def parse_pitch(value):
    match = re.fullmatch(
        r"([A-GH])(isis|eses|is|es|s|#|b)?(-?\d+)",
        str(value)
    )
    if not match:
        raise ValueError(f"Unbekannte Tonhoehe: {value}")

    step, accidental, octave = match.groups()

    alter = {
        None: 0,
        "is": 1,
        "#": 1,
        "isis": 2,
        "es": -1,
        "s": -1,
        "b": -1,
        "eses": -2,
    }[accidental]

    return {
        "step": "B" if step == "H" else step,
        "octave": int(octave),
        "alter": alter,
    }


def make_rests(amount):
    events = []

    for name, length in DURATIONS.values():
        while amount >= length:
            events.append({
                "type": "rest",
                "duration": name,
            })
            amount -= length

    if amount:
        raise ValueError(
            f"Nicht darstellbare Restdauer: {amount}"
        )

    return events


def build_reviewed_score(source, reference):
    score = copy.deepcopy(reference)
    score["title"] = str(reference.get("title") or "ScorePilot reviewed draft")
    score["measures"] = []

    warnings = []
    exported_ids = set()

    lyric_index = {}

    for lyric in source["lyrics"]:
        note_id = lyric.get("selected_note_id")

        if note_id and lyric.get("review_required") is False:
            lyric_index.setdefault(note_id, []).append({
                "text": lyric.get("reviewed_text") or lyric["text"],
                "number": lyric.get("reviewed_verse") or 1,
                "syllabic": lyric.get("reviewed_syllabic") or "single",
                "review_required": False,
            })
        else:
            warnings.append({
                "reason": "unresolved_lyric",
                "id": lyric.get("candidate_id"),
                "text": lyric.get("text"),
            })

    numbers = sorted({
        m["number"] for m in source["measures"]
    })

    for number in numbers:
        voices = [[], [], [], []]
        totals = [Fraction(0) for _ in range(4)]

        candidates = [
            n for n in source["notes"]
            if n["measure"] == number
        ]

        candidates.sort(
            key=lambda n: (n["x"], n["y"])
        )

        for note in candidates:
            note_id = note["source_note_id"]
            voice = VOICE_INDEX.get(
                (note["staff"], note["voice"])
            )
            duration = DURATIONS.get(note["duration"])

            if (
                voice is None
                or duration is None
                or note.get("review_required") is not False
                or note.get("pitch_needs_review")
            ):
                warnings.append({
                    "reason": "unresolved_note",
                    "measure": number - 1,
                    "id": note_id,
                    "staff": note["staff"],
                    "x": note["x"],
                    "y": note["y"],
                    "pitch": note["pitch"],
                    "duration": note["duration"],
                    "voice": note["voice"],
                })
                continue

            name, length = duration

            if totals[voice] + length > 4:
                warnings.append({
                    "reason": "rhythm_overflow",
                    "measure": number - 1,
                    "id": note_id,
                })
                continue

            try:
                pitch = parse_pitch(note["pitch"])
            except ValueError as exc:
                warnings.append({
                    "reason": str(exc),
                    "id": note_id,
                })
                continue

            event = {
                "type": "note",
                "duration": name,
                "pitch": pitch,
            }

            if note_id in lyric_index:
                event["lyrics"] = lyric_index[note_id]

            voices[voice].append(event)
            totals[voice] += length
            exported_ids.add(note_id)

        for voice in range(4):
            missing = Fraction(4) - totals[voice]

            if missing:
                voices[voice].extend(make_rests(missing))

                warnings.append({
                    "reason": "placeholder_rest",
                    "measure": number - 1,
                    "voice": voice + 1,
                    "quarters": str(missing),
                })

        score["measures"].append({
            "number": len(score["measures"]) + 1,
            "voice_staves": [1, 1, 2, 2],
            "voices": voices,
        })

    for rest in source["rests"]:
        warnings.append({
            "reason": "original_rest_requires_placement",
            "measure": rest["measure"] - 1,
            "staff": rest["staff"],
            "x": rest["x"],
            "y": rest["y"],
        })

    report = {
        "status": "draft_not_musically_verified",
        "measures": len(score["measures"]),
        "voices": 4,
        "source_notes": len(source["notes"]),
        "exported_notes": len(exported_ids),
        "exported_note_ids": sorted(exported_ids),
        "warnings": warnings,
    }

    return score, report
