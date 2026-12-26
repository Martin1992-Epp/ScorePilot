# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Minimal, validated MusicXML exporter.

Converts a small, explicit JSON input model (bars in order, explicit
duration and pitch/rest per note, multiple voices using <backup>, one
known time signature) into a MusicXML 3.1 partwise document.

Scope: this is an intermediate step towards a binding .mscz export.
It is standalone, does not touch the page recognizer, does not run
MuseScore, and makes no claim about reproducing any particular source
page count - it only emits MusicXML for the input model it is given.
Missing or ambiguous values are rejected, never guessed.

CLI usage:
    python3 musicxml_export.py input.json output.musicxml
    python3 musicxml_export.py input.json            # writes to stdout

See the JSON model in parse_score()/parse_measure()/parse_note() below.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional
from xml.dom import minidom
from xml.etree import ElementTree as ET


class MusicXMLExportError(ValueError):
    """Raised when the input model is missing, ambiguous or unsupported."""


DIVISIONS = 8  # fixed internal MusicXML <divisions> per quarter note

# duration name -> exact length in quarter notes
DURATION_QUARTERS = {
    "whole": Fraction(4, 1),
    "half": Fraction(2, 1),
    "dotted-half": Fraction(3, 1),
    "quarter": Fraction(1, 1),
    "dotted-quarter": Fraction(3, 2),
    "eighth": Fraction(1, 2),
    "dotted-eighth": Fraction(3, 4),
    "16th": Fraction(1, 4),
    "dotted-16th": Fraction(3, 8),
    "32nd": Fraction(1, 8),
}

# duration name -> MusicXML base <type> text (dot handled separately)
DURATION_TYPE = {
    "whole": "whole",
    "half": "half",
    "dotted-half": "half",
    "quarter": "quarter",
    "dotted-quarter": "quarter",
    "eighth": "eighth",
    "dotted-eighth": "eighth",
    "16th": "16th",
    "dotted-16th": "16th",
    "32nd": "32nd",
}

ALLOWED_TIME_SIGNATURES = {
    (4, 4), (3, 4), (2, 4), (2, 2),
    (6, 8), (3, 8), (9, 8), (12, 8),
}

PITCH_STEPS = set("ABCDEFG")


@dataclass(frozen=True)
class Pitch:
    step: str
    octave: int
    alter: int = 0


@dataclass(frozen=True)
class Lyric:
    text: str
    number: int = 1
    syllabic: str = "single"


@dataclass(frozen=True)
class NoteEvent:
    is_rest: bool
    duration: str  # key into DURATION_QUARTERS
    pitch: Optional[Pitch] = None
    lyrics: tuple[Lyric, ...] = ()
    chord_pitches: tuple[Pitch, ...] = ()


@dataclass(frozen=True)
class TimeSignature:
    beats: int
    beat_type: int

    @property
    def measure_quarters(self) -> Fraction:
        return Fraction(self.beats, 1) * Fraction(4, self.beat_type)


@dataclass(frozen=True)
class Clef:
    sign: str
    line: int
    octave_change: int = 0


@dataclass(frozen=True)
class Score:
    time_signature: TimeSignature
    measures: list  # list[list[list[NoteEvent]]] -> measure -> voice -> notes
    title: Optional[str] = None
    staves: int = 1
    clefs: tuple[Clef, ...] = ()
    key_fifths: Optional[int] = None
    voice_staves: tuple[tuple[int, ...], ...] = ()
    explicit_staves: bool = False


def parse_time_signature(raw) -> TimeSignature:
    if not isinstance(raw, dict):
        raise MusicXMLExportError(
            "time_signature fehlt oder ist kein Objekt mit 'beats' und 'beat_type'."
        )
    beats = raw.get("beats")
    beat_type = raw.get("beat_type")
    if not isinstance(beats, int) or not isinstance(beat_type, int):
        raise MusicXMLExportError(
            "time_signature.beats und time_signature.beat_type muessen explizite "
            "ganze Zahlen sein."
        )
    if (beats, beat_type) not in ALLOWED_TIME_SIGNATURES:
        raise MusicXMLExportError(
            f"Unbekannte oder nicht unterstuetzte Taktart {beats}/{beat_type}. "
            f"Unterstuetzt werden: {sorted(ALLOWED_TIME_SIGNATURES)}. "
            "Es wird keine Taktart geraten."
        )
    return TimeSignature(beats, beat_type)


def parse_pitch(raw, where: str) -> Pitch:
    if not isinstance(raw, dict):
        raise MusicXMLExportError(
            f"{where}: Note benoetigt ein explizites 'pitch'-Objekt (step, octave)."
        )
    step = raw.get("step")
    octave = raw.get("octave")
    alter = raw.get("alter", 0)
    if not isinstance(step, str) or step.upper() not in PITCH_STEPS:
        raise MusicXMLExportError(f"{where}: pitch.step muss einer von A-G sein, nicht {step!r}.")
    if not isinstance(octave, int):
        raise MusicXMLExportError(f"{where}: pitch.octave fehlt oder ist keine ganze Zahl.")
    if not isinstance(alter, int):
        raise MusicXMLExportError(f"{where}: pitch.alter muss eine ganze Zahl sein, falls angegeben.")
    return Pitch(step=step.upper(), octave=octave, alter=alter)


def parse_lyrics(raw, where: str) -> tuple[Lyric, ...]:
    if not isinstance(raw, list):
        raise MusicXMLExportError(
            f"{where}: lyrics muss eine Liste sein."
        )

    lyrics = []
    used_numbers = set()

    for item in raw:
        if not isinstance(item, dict):
            raise MusicXMLExportError(
                f"{where}: Ungueltiger Liedtexteintrag."
            )

        text = item.get("text")
        number = item.get("number", 1)
        syllabic = item.get("syllabic")

        if not isinstance(text, str) or not text.strip():
            raise MusicXMLExportError(
                f"{where}: Liedtext fehlt oder ist leer."
            )

        if any(
            ord(c) not in (9, 10, 13)
            and not (
                32 <= ord(c) <= 0xD7FF
                or 0xE000 <= ord(c) <= 0xFFFD
                or 0x10000 <= ord(c) <= 0x10FFFF
            )
            for c in text
        ):
            raise MusicXMLExportError(
                f"{where}: Ungueltiges XML-Zeichen im Liedtext."
            )

        if type(number) is not int or number < 1:
            raise MusicXMLExportError(
                f"{where}: Strophennummer muss positiv sein."
            )

        if number in used_numbers:
            raise MusicXMLExportError(
                f"{where}: Doppelte Strophennummer."
            )

        if syllabic not in ("single", "begin", "middle", "end"):
            raise MusicXMLExportError(
                f"{where}: Ungueltiger oder fehlender Silbentyp."
            )

        if item.get("review_required", False) is not False:
            raise MusicXMLExportError(
                f"{where}: Liedtext muss zuerst geprueft werden."
            )

        used_numbers.add(number)

        lyrics.append(
            Lyric(
                text=text.strip(),
                number=number,
                syllabic=syllabic
            )
        )

    return tuple(lyrics)


def parse_note(raw, where: str) -> NoteEvent:
    if not isinstance(raw, dict):
        raise MusicXMLExportError(f"{where}: Eintrag ist kein Objekt.")
    note_type = raw.get("type")
    if note_type not in ("note", "rest"):
        raise MusicXMLExportError(f"{where}: 'type' muss 'note' oder 'rest' sein, nicht {note_type!r}.")
    duration = raw.get("duration")
    if duration not in DURATION_QUARTERS:
        raise MusicXMLExportError(
            f"{where}: unbekannte oder fehlende duration {duration!r}. "
            f"Unterstuetzt: {sorted(DURATION_QUARTERS)}."
        )
    lyrics = parse_lyrics(raw.get("lyrics", []), where)

    extra = raw.get("chord_pitches", [])
    if not isinstance(extra, list):
        raise MusicXMLExportError(f"{where}: chord_pitches muss eine Liste sein.")
    if note_type == "rest":
        if extra:
            raise MusicXMLExportError(f"{where}: Akkord an Pause unzulaessig.")
        if lyrics:
            raise MusicXMLExportError(
                f"{where}: Liedtext an einer Pause ist unzulaessig."
            )
        return NoteEvent(is_rest=True, duration=duration, pitch=None)

    pitch = parse_pitch(raw.get("pitch"), where)

    chord_pitches = tuple(parse_pitch(p, where) for p in extra)
    if len(set((pitch,) + chord_pitches)) != 1 + len(chord_pitches):
        raise MusicXMLExportError(f"{where}: doppelte Akkordtonhoehe.")

    return NoteEvent(
        is_rest=False,
        duration=duration,
        pitch=pitch,
        lyrics=lyrics,
        chord_pitches=chord_pitches
    )


def parse_voice(raw, where: str, expected_quarters: Fraction) -> list:
    if not isinstance(raw, list) or not raw:
        raise MusicXMLExportError(f"{where}: Stimme muss eine nicht-leere Liste von Noten/Pausen sein.")
    notes = [parse_note(item, f"{where}[{i}]") for i, item in enumerate(raw)]
    total = sum((DURATION_QUARTERS[n.duration] for n in notes), Fraction(0))
    if total != expected_quarters:
        raise MusicXMLExportError(
            f"{where}: Summe der Notendauern ({total}) entspricht nicht der Taktlaenge "
            f"({expected_quarters}) laut Taktart. Es wird nicht automatisch aufgefuellt "
            "oder gekuerzt."
        )
    return notes


def parse_measure(raw, index: int, expected_quarters: Fraction) -> list:
    where = f"Takt #{index + 1}"
    if not isinstance(raw, dict):
        raise MusicXMLExportError(f"{where}: Takt ist kein Objekt.")
    number = raw.get("number")
    if not isinstance(number, int):
        raise MusicXMLExportError(f"{where}: 'number' fehlt oder ist keine ganze Zahl.")
    if number != index + 1:
        raise MusicXMLExportError(
            f"{where}: Takt-Nummer {number} ist nicht fortlaufend (erwartet {index + 1}). "
            "Takte muessen explizit in Reihenfolge angegeben werden."
        )
    voices_raw = raw.get("voices")
    if not isinstance(voices_raw, list) or not voices_raw:
        raise MusicXMLExportError(f"{where}: 'voices' fehlt oder ist leer.")
    return [
        parse_voice(v, f"{where} Stimme {vi + 1}", expected_quarters)
        for vi, v in enumerate(voices_raw)
    ]


def parse_score(data) -> Score:
    if not isinstance(data, dict):
        raise MusicXMLExportError("Eingabe muss ein JSON-Objekt sein.")
    explicit_staves = "staves" in data
    staves = data.get("staves", 1)

    if type(staves) is not int or not 1 <= staves <= 16:
        raise MusicXMLExportError(
            "Notensystem-Anzahl muss zwischen 1 und 16 liegen."
        )

    clefs = []
    raw_clefs = data.get("clefs")

    if explicit_staves or "clefs" in data:
        if not isinstance(raw_clefs, list) or len(raw_clefs) != staves:
            raise MusicXMLExportError(
                "Fuer jedes Notensystem ist ein expliziter Schluessel erforderlich."
            )

        for item in raw_clefs:
            if not isinstance(item, dict):
                raise MusicXMLExportError("Ungueltiger Notenschluessel.")

            sign = item.get("sign")
            line = item.get("line")
            octave = item.get("octave_change", 0)

            if (
                sign not in ("G", "F", "C")
                or type(line) is not int
                or not 1 <= line <= 5
                or type(octave) is not int
                or octave not in (-2, -1, 0, 1, 2)
            ):
                raise MusicXMLExportError("Ungueltiger Notenschluessel.")

            clefs.append(Clef(sign, line, octave))

    key_fifths = data.get("key_fifths")

    if "key_fifths" in data and (
        type(key_fifths) is not int
        or not -7 <= key_fifths <= 7
    ):
        raise MusicXMLExportError("Ungueltige Tonartvorzeichen.")
    time_signature = parse_time_signature(data.get("time_signature"))
    measures_raw = data.get("measures")
    if not isinstance(measures_raw, list) or not measures_raw:
        raise MusicXMLExportError("'measures' fehlt oder ist leer. Mindestens ein Takt ist erforderlich.")
    expected_quarters = time_signature.measure_quarters
    measures = [parse_measure(m, i, expected_quarters) for i, m in enumerate(measures_raw)]
    voice_staves = []

    for raw, voices in zip(measures_raw, measures):
        mapping = raw.get("voice_staves")

        if not explicit_staves:
            if "voice_staves" in raw:
                raise MusicXMLExportError(
                    "Notensystem-Zuordnung ohne explizite Notensysteme."
                )
            mapping = [1] * len(voices)
        else:
            if (
                not isinstance(mapping, list)
                or len(mapping) != len(voices)
                or any(
                    type(n) is not int or not 1 <= n <= staves
                    for n in mapping
                )
                or set(mapping) != set(range(1, staves + 1))
            ):
                raise MusicXMLExportError(
                    "Ungueltige oder unvollstaendige Notensystem-Zuordnung."
                )

            if any(mapping.count(n) > 4 for n in range(1, staves + 1)):
                raise MusicXMLExportError(
                    "Maximal vier Stimmen je Notensystem."
                )

        voice_staves.append(tuple(mapping))

    if explicit_staves and any(
        mapping != voice_staves[0]
        for mapping in voice_staves
    ):
        raise MusicXMLExportError(
            "Wechselnde Stimmenzuordnung wird noch nicht unterstuetzt."
        )

    title = data.get("title")
    if title is not None and not isinstance(title, str):
        raise MusicXMLExportError("'title' muss, falls angegeben, eine Zeichenkette sein.")
    return Score(
        time_signature=time_signature,
        measures=measures,
        title=title,
        staves=staves,
        clefs=tuple(clefs),
        key_fifths=key_fifths,
        voice_staves=tuple(voice_staves),
        explicit_staves=explicit_staves,
    )


def build_musicxml(score: Score) -> ET.Element:
    root = ET.Element("score-partwise", version="3.1")
    part_list = ET.SubElement(root, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id="P1")
    ET.SubElement(score_part, "part-name").text = score.title or "Music"

    part = ET.SubElement(root, "part", id="P1")
    measure_divisions = int(score.time_signature.measure_quarters * DIVISIONS)

    for m_index, voices in enumerate(score.measures):
        measure_el = ET.SubElement(part, "measure", number=str(m_index + 1))
        if m_index == 0:
            attributes = ET.SubElement(measure_el, "attributes")
            ET.SubElement(attributes, "divisions").text = str(DIVISIONS)
            if score.key_fifths is not None:
                key = ET.SubElement(attributes, "key")
                ET.SubElement(key, "fifths").text = str(score.key_fifths)

            time_el = ET.SubElement(attributes, "time")
            ET.SubElement(time_el, "beats").text = str(score.time_signature.beats)
            ET.SubElement(time_el, "beat-type").text = str(score.time_signature.beat_type)

            if score.explicit_staves:
                ET.SubElement(attributes, "staves").text = str(score.staves)

            for staff_number, clef in enumerate(score.clefs, 1):
                clef_el = ET.SubElement(
                    attributes, "clef", number=str(staff_number)
                )
                ET.SubElement(clef_el, "sign").text = clef.sign
                ET.SubElement(clef_el, "line").text = str(clef.line)

                if clef.octave_change:
                    ET.SubElement(
                        clef_el, "clef-octave-change"
                    ).text = str(clef.octave_change)

        for v_index, notes in enumerate(voices):
            if v_index > 0:
                backup = ET.SubElement(measure_el, "backup")
                ET.SubElement(backup, "duration").text = str(measure_divisions)
            for note in notes:
                note_el = ET.SubElement(measure_el, "note")
                if note.is_rest:
                    ET.SubElement(note_el, "rest")
                else:
                    pitch_el = ET.SubElement(note_el, "pitch")
                    ET.SubElement(pitch_el, "step").text = note.pitch.step
                    if note.pitch.alter:
                        ET.SubElement(pitch_el, "alter").text = str(note.pitch.alter)
                    ET.SubElement(pitch_el, "octave").text = str(note.pitch.octave)
                duration_divisions = int(DURATION_QUARTERS[note.duration] * DIVISIONS)
                ET.SubElement(note_el, "duration").text = str(duration_divisions)
                ET.SubElement(note_el, "voice").text = str(v_index + 1)
                ET.SubElement(note_el, "type").text = DURATION_TYPE[note.duration]
                if note.duration.startswith("dotted-"):
                    ET.SubElement(note_el, "dot")

                if score.explicit_staves:
                    ET.SubElement(note_el, "staff").text = str(
                        score.voice_staves[m_index][v_index]
                    )

                for lyric in note.lyrics:
                    lyric_el = ET.SubElement(
                        note_el,
                        "lyric",
                        number=str(lyric.number)
                    )

                    ET.SubElement(
                        lyric_el, "syllabic"
                    ).text = lyric.syllabic

                    ET.SubElement(
                        lyric_el, "text"
                    ).text = lyric.text

                for chord_pitch in note.chord_pitches:
                    chord_el = ET.SubElement(measure_el, "note")
                    ET.SubElement(chord_el, "chord")
                    pitch_el = ET.SubElement(chord_el, "pitch")
                    ET.SubElement(pitch_el, "step").text = chord_pitch.step
                    if chord_pitch.alter:
                        ET.SubElement(pitch_el, "alter").text = str(chord_pitch.alter)
                    ET.SubElement(pitch_el, "octave").text = str(chord_pitch.octave)
                    for tag in ("duration", "voice", "type", "dot", "staff"):
                        child = note_el.find(tag)
                        if child is not None:
                            ET.SubElement(chord_el, tag).text = child.text

    return root


def to_xml_string(score: Score) -> str:
    root = build_musicxml(score)
    rough = ET.tostring(root, encoding="unicode")
    pretty = minidom.parseString(rough).toprettyxml(indent="  ")
    body = "\n".join(line for line in pretty.splitlines()[1:] if line.strip())
    declaration = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE score-partwise PUBLIC '
        '"-//Recordare//DTD MusicXML 3.1 Partwise//EN" '
        '"http://www.musicxml.org/dtds/partwise.dtd">\n'
    )
    return declaration + body + "\n"


def export_musicxml(data) -> str:
    """Validate a neutral JSON input model and render it as MusicXML text."""
    score = parse_score(data)
    return to_xml_string(score)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validierter MusicXML-Export aus einem neutralen JSON-Eingabemodell. "
            "Zwischenschritt Richtung .mscz - kein MuseScore-Lauf, keine Aussage "
            "ueber die Seitenzahl der Originalvorlage."
        )
    )
    parser.add_argument("input", help="Pfad zur JSON-Eingabedatei")
    parser.add_argument(
        "output", nargs="?", help="Pfad zur Ausgabedatei (.musicxml). Ohne Angabe: stdout"
    )
    args = parser.parse_args(argv)

    with open(args.input, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    try:
        xml_text = export_musicxml(data)
    except MusicXMLExportError as exc:
        print(f"Eingabe abgelehnt: {exc}", file=sys.stderr)
        return 1

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(xml_text)
    else:
        sys.stdout.write(xml_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
