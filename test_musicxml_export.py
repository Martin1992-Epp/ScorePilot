# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
import json
import os
import sys
import tempfile
import unittest
from io import StringIO
from xml.etree import ElementTree as ET

import musicxml_export as mx


def _voice(*events):
    return list(events)


def _note(duration, step=None, octave=None, alter=0):
    if step is None:
        return {"type": "rest", "duration": duration}
    pitch = {"step": step, "octave": octave}
    if alter:
        pitch["alter"] = alter
    return {"type": "note", "duration": duration, "pitch": pitch}


class ParseAndExportTests(unittest.TestCase):
    def test_simple_single_voice_four_four(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [
                        _voice(
                            _note("quarter", "C", 4),
                            _note("quarter", "D", 4),
                            _note("quarter", "E", 4),
                            _note("quarter", "F", 4),
                        )
                    ],
                }
            ],
        }
        xml_text = mx.export_musicxml(data)
        root = ET.fromstring(xml_text)
        notes = root.findall("./part/measure/note")
        self.assertEqual(len(notes), 4)
        self.assertEqual(root.find("./part/measure").get("number"), "1")
        self.assertEqual(root.find("./part/measure/attributes/divisions").text, "8")
        self.assertEqual(root.find("./part/measure/attributes/time/beats").text, "4")
        self.assertEqual(root.find("./part/measure/attributes/time/beat-type").text, "4")
        self.assertIsNone(root.find("./part/measure/backup"))

    def test_multiple_voices_inserts_backup_with_measure_duration(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [
                        _voice(_note("whole", "C", 4)),
                        _voice(_note("half", "E", 4), _note("half", "G", 4)),
                    ],
                }
            ],
        }
        xml_text = mx.export_musicxml(data)
        root = ET.fromstring(xml_text)
        backups = root.findall("./part/measure/backup")
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].find("duration").text, str(4 * mx.DIVISIONS))
        voice_numbers = [n.text for n in root.findall("./part/measure/note/voice")]
        self.assertEqual(voice_numbers, ["1", "2", "2"])

    def test_rest_emits_rest_element_without_pitch(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [{"number": 1, "voices": [_voice(_note("whole"))]}],
        }
        xml_text = mx.export_musicxml(data)
        root = ET.fromstring(xml_text)
        note_el = root.find("./part/measure/note")
        self.assertIsNotNone(note_el.find("rest"))
        self.assertIsNone(note_el.find("pitch"))

    def test_dotted_duration_emits_dot_element(self):
        data = {
            "time_signature": {"beats": 3, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [_voice(_note("dotted-half", "G", 3))],
                }
            ],
        }
        xml_text = mx.export_musicxml(data)
        root = ET.fromstring(xml_text)
        note_el = root.find("./part/measure/note")
        self.assertIsNotNone(note_el.find("dot"))
        self.assertEqual(note_el.find("type").text, "half")
        self.assertEqual(note_el.find("duration").text, str(3 * mx.DIVISIONS))


class ValidationRejectionTests(unittest.TestCase):
    def test_rejects_unknown_time_signature(self):
        data = {
            "time_signature": {"beats": 5, "beat_type": 4},
            "measures": [{"number": 1, "voices": [_voice(_note("whole"))]}],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)

    def test_rejects_note_without_pitch(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [[{"type": "note", "duration": "whole"}]],
                }
            ],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)

    def test_rejects_unknown_duration_string(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {"number": 1, "voices": [[{"type": "rest", "duration": "sixty-fourth"}]]}
            ],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)

    def test_rejects_voice_duration_not_matching_measure_length(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [_voice(_note("quarter", "C", 4), _note("quarter", "D", 4))],
                }
            ],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)

    def test_rejects_out_of_order_measure_number(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {"number": 1, "voices": [_voice(_note("whole"))]},
                {"number": 3, "voices": [_voice(_note("whole"))]},
            ],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)

    def test_rejects_non_integer_octave(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [
                {
                    "number": 1,
                    "voices": [[{
                        "type": "note",
                        "duration": "whole",
                        "pitch": {"step": "C", "octave": "4"},
                    }]],
                }
            ],
        }
        with self.assertRaises(mx.MusicXMLExportError):
            mx.export_musicxml(data)


class CLITests(unittest.TestCase):
    def test_cli_writes_output_file(self):
        data = {
            "time_signature": {"beats": 4, "beat_type": 4},
            "measures": [{"number": 1, "voices": [_voice(_note("whole", "C", 4))]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            input_path = os.path.join(tmp, "in.json")
            output_path = os.path.join(tmp, "out.musicxml")
            with open(input_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)

            exit_code = mx.main([input_path, output_path])

            self.assertEqual(exit_code, 0)
            with open(output_path, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("score-partwise", content)
            ET.fromstring(content)

    def test_cli_rejects_invalid_input_with_nonzero_exit(self):
        data = {
            "time_signature": {"beats": 5, "beat_type": 4},
            "measures": [{"number": 1, "voices": [_voice(_note("whole"))]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            input_path = os.path.join(tmp, "in.json")
            with open(input_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)

            stderr = StringIO()
            old_stderr = sys.stderr
            sys.stderr = stderr
            try:
                exit_code = mx.main([input_path])
            finally:
                sys.stderr = old_stderr

            self.assertEqual(exit_code, 1)
            self.assertIn("abgelehnt", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
