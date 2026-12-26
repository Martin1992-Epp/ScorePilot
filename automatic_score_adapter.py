# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
import copy
from fractions import Fraction
from itertools import groupby
from xml.etree import ElementTree as ET

from reviewed_score_adapter import parse_pitch, make_rests
from musicxml_export import export_musicxml

DURATIONS = {
    "1/1": ("whole", Fraction(4)),
    "1/2": ("half", Fraction(2)),
    "1/4": ("quarter", Fraction(1)),
    "1/8": ("eighth", Fraction(1, 2)),
    "1/16": ("16th", Fraction(1, 4)),
    "1/32": ("32nd", Fraction(1, 8)),
    "3/4": ("dotted-half", Fraction(3)),
    "3/8": ("dotted-quarter", Fraction(3, 2)),
    "3/16": ("dotted-eighth", Fraction(3, 4)),
    "3/32": ("dotted-16th", Fraction(3, 8)),
}

def voice_index(note, staffs):
    stem = note.get("stem_id")
    if not isinstance(stem, (list, tuple)) or len(stem) != 5 or stem[-1] not in ("up", "down"):
        return None

    if note["staff"] not in staffs:
        return None

    index = staffs.index(note["staff"]) * 2 + int(stem[-1] == "down")
    return index if 0 <= index < 4 else None


def reconstruct(source, reference):
    score = copy.deepcopy(reference)
    score["title"] = "Chor"
    score["measures"] = []

    notes = source["notes"]
    staffs = sorted({m["staff"] for m in source["measures"]})
    numbers = sorted({m["number"] for m in source["measures"]})

    if len(staffs) != 2:
        raise ValueError("Zwei Notenzeilen erforderlich")

    report = {
        "status": "automatic_draft_not_verified",
        "source_notes": len(notes),
        "exported_notes": 0,
        "reviewed_notes": 0,
        "provisional_notes": 0,
        "placeholder_rests": 0,
        "exported_lyrics": 0,
        "warnings": [],
        "measure_mapping": {},
    }

    metadata = {}
    positions = {}
    used_ids = set()

    for index, number in enumerate(numbers, 1):
        voices = [[], [], [], []]

        report["measure_mapping"][str(index)] = {
            "recognized": number,
            "printed_candidate": number - 1,
        }

        candidates = [
            n for n in notes if n["measure"] == number
        ]

        for v in range(4):
            group = [
                n for n in candidates
                if voice_index(n, staffs) == v
            ]

            group.sort(key=lambda n: (n["x"], n["y"]))

            valid = []
            seen_stems = set()
            ambiguous = False

            for note in group:
                duration = DURATIONS.get(note.get("duration"))
                stem = tuple(note.get("stem_id") or [])

                if not duration:
                    ambiguous = True
                    continue

                if stem in seen_stems:
                    ambiguous = True
                    continue

                seen_stems.add(stem)

                try:
                    pitch = parse_pitch(note["pitch"])
                except ValueError:
                    ambiguous = True
                    continue

                valid.append((note, duration, pitch))

            total = sum(
                (d[1] for _, d, _ in valid),
                Fraction(0)
            )

            # Keine willkuerliche Kuerzung uebervoller Stimmen.
            if total > 4 or ambiguous:
                valid = []
                total = Fraction(0)

                report["warnings"].append({
                    "reason": "ambiguous_voice_or_chord",
                    "measure": number,
                    "voice": v + 1,
                })

            # Bei fehlenden Zeitpositionen keine Noten
            # ungeprueft an den Taktanfang verschieben.
            if total != 4:
                valid = []
                total = Fraction(0)

                report["warnings"].append({
                    "reason": "unresolved_timing",
                    "measure": number,
                    "voice": v + 1,
                })

            for note, duration, pitch in valid:
                note_id = note["source_note_id"]
                event_index = len(voices[v])

                reviewed = (
                    note.get("review_required") is False
                    and not note.get("pitch_needs_review")
                )

                event = {
                    "type": "note",
                    "duration": duration[0],
                    "pitch": pitch,
                }

                voices[v].append(event)

                key = (index, v, event_index)

                metadata[key] = {
                    "reviewed": reviewed,
                    "source_id": note_id,
                    "placeholder": False,
                }

                positions[note_id] = (key, event)
                used_ids.add(note_id)

                report["exported_notes"] += 1

                if reviewed:
                    report["reviewed_notes"] += 1
                else:
                    report["provisional_notes"] += 1

            if total < 4:
                for rest in make_rests(Fraction(4) - total):
                    key = (index, v, len(voices[v]))

                    metadata[key] = {
                        "reviewed": False,
                        "placeholder": True,
                    }

                    voices[v].append(rest)
                    report["placeholder_rests"] += 1

        score["measures"].append({
            "number": index,
            "voice_staves": [1, 1, 2, 2],
            "voices": voices,
        })

    # Liedtext: gepruefte Zuordnung bevorzugen.
    # Automatische Zuordnung bleibt explizit vorlaeufig.
    occupied = set()

    for lyric in source["lyrics"]:
        selected = lyric.get("selected_note_id")

        reviewed = (
            lyric.get("review_required") is False
            and selected in positions
        )

        if reviewed:
            note_id = selected
        else:
            available = [
                n for n in lyric.get("candidate_note_ids", [])
                if n in positions
            ]

            if not available:
                report["warnings"].append({
                    "reason": "unresolved_lyric",
                    "id": lyric.get("candidate_id"),
                    "text": lyric.get("text"),
                })
                continue

            available.sort(
                key=lambda n: positions[n][0]
            )

            note_id = available[0]

        key, event = positions[note_id]

        verse = lyric.get("reviewed_verse") or 1

        if (key, verse) in occupied:
            report["warnings"].append({
                "reason": "lyric_collision",
                "id": lyric.get("candidate_id"),
            })
            continue

        text = lyric.get("reviewed_text") or lyric.get("text")
        syllabic = (
            lyric.get("reviewed_syllabic")
            or lyric.get("syllabic_candidate")
            or "single"
        )

        if not text:
            continue

        if syllabic not in ("single", "begin", "middle", "end"):
            syllabic = "single"

        occupied.add((key, verse))

        metadata[key].setdefault("lyrics", []).append({
            "text": text,
            "number": verse,
            "syllabic": syllabic,
            "reviewed": reviewed,
        })

        report["exported_lyrics"] += 1

    report["omitted_note_ids"] = sorted(
        n["source_note_id"]
        for n in notes
        if n["source_note_id"] not in used_ids
    )

    report["omitted_notes"] = len(report["omitted_note_ids"])

    report["unplaced_original_rests"] = copy.deepcopy(
        source.get("rests", [])
    )

    return score, metadata, report


def render_marked_musicxml(score, metadata, report):
    root = ET.fromstring(export_musicxml(score))

    # Titel nicht als langer Instrumentenname darstellen.
    work = ET.Element("work")
    ET.SubElement(work, "work-title").text = (
        str(score.get("title") or "ScorePilot export")
    )
    root.insert(0, work)

    for part_name in root.findall(".//part-name"):
        part_name.text = "Chor"

    for measure in root.findall("./part/measure"):
        index = int(measure.attrib["number"])
        counters = {}

        for note in measure.findall("note"):
            voice = int(note.findtext("voice", "1")) - 1
            event_index = counters.get(voice, 0)
            counters[voice] = event_index + 1

            info = metadata[(index, voice, event_index)]

            if info.get("placeholder"):
                note.set("color", "#D97706")
            elif not info.get("reviewed"):
                note.set("color", "#CC2222")

            for lyric in info.get("lyrics", []):
                element = ET.SubElement(note, "lyric", {
                    "number": str(lyric["number"]),
                    "color": (
                        "#000000" if lyric["reviewed"]
                        else "#CC2222"
                    ),
                })

                ET.SubElement(
                    element, "syllabic"
                ).text = lyric["syllabic"]

                ET.SubElement(
                    element, "text"
                ).text = lyric["text"]

        measure.set(
            "number",
            str(report["measure_mapping"][str(index)]
                ["printed_candidate"])
        )

        # Sichtbarer Warnhinweis auch dann, wenn MuseScore
        # die MusicXML-Farben nicht uebernimmt.
        uncertain = any(
            not info.get("reviewed")
            or any(
                not lyric["reviewed"]
                for lyric in info.get("lyrics", [])
            )
            for key, info in metadata.items()
            if key[0] == index
        )

        if uncertain:
            direction = ET.Element(
                "direction", {"placement": "above"}
            )
            dtype = ET.SubElement(direction, "direction-type")
            ET.SubElement(dtype, "words", {
                "color": "#CC2222",
                "font-size": "9",
            }).text = "PRUEFEN"

            ET.SubElement(direction, "staff").text = "1"

            attributes = measure.find("attributes")

            insert_at = (
                list(measure).index(attributes) + 1
                if attributes is not None else 0
            )

            measure.insert(insert_at, direction)

    return ET.tostring(
        root, encoding="unicode", xml_declaration=True
    )
