# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Tests for mscz_export.py.

Important: there is no real MuseScore installation available to this test
suite. Every "engine" used below is a small synthetic Python test double
written to a temp directory at test run time, standing in for the shape of
a MuseScore CLI call (`<engine> -o <output> <input>`, exit code, stdout/
stderr). These tests check mscz_export's own safety logic (missing/non-
executable engine, timeout, non-zero exit, implausible output, overwrite
protection, atomic temp-file handling, input left untouched) - they are
NOT a test against real MuseScore and make no claim about any particular
page count of any real score.
"""

import hashlib
import os
import stat
import sys
import tempfile
import textwrap
import unittest
import zipfile
from pathlib import Path

import mscz_export as mscz

MINIMAL_MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN"
  "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="3.1">
  <part-list>
    <score-part id="P1"><part-name>Music</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><type>whole</type></note>
    </measure>
  </part>
</score-partwise>
"""


def _write_fake_engine(directory: str, name: str, body: str, **fmt) -> str:
    """Write a synthetic MuseScore-CLI test double (not real MuseScore)."""
    path = os.path.join(directory, name)
    script = f"#!{sys.executable}\n" + textwrap.dedent(body).format(**fmt)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(path, 0o755)
    return path


FAKE_ENGINE_SUCCESS = """
    import sys, zipfile
    out = sys.argv[sys.argv.index("-o") + 1]
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("score.mscx", "<museScore version=\\"4.20\\"></museScore>")
    sys.exit(0)
"""

FAKE_ENGINE_BROKEN_OUTPUT = """
    import sys
    out = sys.argv[sys.argv.index("-o") + 1]
    with open(out, "w") as fh:
        fh.write("not actually a zip container")
    sys.exit(0)
"""

FAKE_ENGINE_FAILS = """
    import sys
    sys.stderr.write("synthetic engine: unsupported input\\n")
    sys.exit(2)
"""

FAKE_ENGINE_HANGS = """
    import time
    time.sleep(5)
"""

FAKE_ENGINE_REQUIRES_MSCZ_SUFFIX = """
    import sys, zipfile
    out = sys.argv[sys.argv.index("-o") + 1]
    if not out.endswith(".mscz"):
        sys.stderr.write(
            "synthetic engine: output path must end with .mscz - MuseScore "
            "detects the export format from the file extension\\n"
        )
        sys.exit(3)
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("score.mscx", "<museScore version=\\"4.20\\"></museScore>")
    sys.exit(0)
"""

# {dest!r} is substituted with the real, final destination path by
# _write_fake_engine(..., dest=...) - this fake engine plays the role of a
# second program that creates the real destination file while the
# MuseScore run is still in progress (a TOCTOU race on publish).
FAKE_ENGINE_CREATES_DESTINATION_DURING_RUN = """
    import sys, zipfile
    out = sys.argv[sys.argv.index("-o") + 1]
    with open({dest!r}, "wb") as fh:
        fh.write(b"created concurrently by another program")
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("score.mscx", "<museScore version=\\"4.20\\"></museScore>")
    sys.exit(0)
"""


class MsczExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.input_path = os.path.join(self.tmp.name, "in.musicxml")
        with open(self.input_path, "w", encoding="utf-8") as fh:
            fh.write(MINIMAL_MUSICXML)
        self.output_path = os.path.join(self.tmp.name, "out.mscz")

    def _input_hash(self) -> str:
        return hashlib.sha256(Path(self.input_path).read_bytes()).hexdigest()

    def _leftover_tmp_dirs(self):
        return list(Path(self.tmp.name).glob(".mscz_export-*"))

    def test_success_writes_plausible_mscz_and_leaves_input_untouched(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok", FAKE_ENGINE_SUCCESS)
        before = self._input_hash()

        result = mscz.export_mscz(self.input_path, self.output_path, engine)

        self.assertEqual(result, self.output_path)
        self.assertTrue(os.path.isfile(self.output_path))
        self.assertTrue(zipfile.is_zipfile(self.output_path))
        with zipfile.ZipFile(self.output_path) as zf:
            self.assertTrue(any(n.endswith(".mscx") for n in zf.namelist()))
        self.assertEqual(self._input_hash(), before, "input MusicXML must not be modified")
        self.assertEqual(self._leftover_tmp_dirs(), [])

    def test_missing_engine_raises_clear_error(self):
        missing = os.path.join(self.tmp.name, "does-not-exist")
        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, missing)
        self.assertIn("nicht gefunden", str(ctx.exception))
        self.assertFalse(os.path.exists(self.output_path))

    def test_non_executable_engine_raises_clear_error(self):
        not_exec = os.path.join(self.tmp.name, "mscore_not_exec")
        with open(not_exec, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho no\n")
        os.chmod(not_exec, stat.S_IRUSR | stat.S_IWUSR)  # no execute bit

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, not_exec)
        self.assertIn("nicht ausführbar", str(ctx.exception))

    def test_missing_input_raises_clear_error(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok2", FAKE_ENGINE_SUCCESS)
        missing_input = os.path.join(self.tmp.name, "missing.musicxml")
        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(missing_input, self.output_path, engine)
        self.assertIn("MusicXML-Eingabedatei nicht gefunden", str(ctx.exception))

    def test_engine_nonzero_exit_raises_with_stderr_and_no_leftovers(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_fail", FAKE_ENGINE_FAILS)
        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, engine)
        self.assertIn("Fehlercode 2", str(ctx.exception))
        self.assertIn("unsupported input", str(ctx.exception))
        self.assertFalse(os.path.exists(self.output_path))
        self.assertEqual(self._leftover_tmp_dirs(), [])

    def test_implausible_output_is_rejected_and_not_moved_into_place(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_broken", FAKE_ENGINE_BROKEN_OUTPUT)
        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, engine)
        self.assertIn("kein plausibler", str(ctx.exception))
        self.assertFalse(os.path.exists(self.output_path))
        self.assertEqual(self._leftover_tmp_dirs(), [])

    def test_timeout_is_bounded_and_reported_clearly(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_hang", FAKE_ENGINE_HANGS)
        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, engine, timeout=0.3)
        self.assertIn("Timeout", str(ctx.exception))
        self.assertFalse(os.path.exists(self.output_path))

    def test_existing_output_is_not_overwritten_without_explicit_flag(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok3", FAKE_ENGINE_SUCCESS)
        with open(self.output_path, "wb") as fh:
            fh.write(b"pre-existing user file")

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, engine)
        self.assertIn("existiert bereits", str(ctx.exception))
        with open(self.output_path, "rb") as fh:
            self.assertEqual(fh.read(), b"pre-existing user file")

    def test_existing_output_is_replaced_with_explicit_overwrite(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok4", FAKE_ENGINE_SUCCESS)
        with open(self.output_path, "wb") as fh:
            fh.write(b"pre-existing user file")

        result = mscz.export_mscz(self.input_path, self.output_path, engine, overwrite=True)

        self.assertEqual(result, self.output_path)
        self.assertTrue(zipfile.is_zipfile(self.output_path))

    def test_engine_is_called_with_a_real_mscz_extension_for_format_detection(self):
        # MuseScore picks its export format from the output path's suffix,
        # so the temp file handed to the engine must itself end in ".mscz"
        # (not e.g. ".mscz.tmp"). This fake engine refuses anything else.
        engine = _write_fake_engine(
            self.tmp.name, "fake_mscore_strict", FAKE_ENGINE_REQUIRES_MSCZ_SUFFIX
        )
        before = self._input_hash()

        result = mscz.export_mscz(self.input_path, self.output_path, engine)

        self.assertEqual(result, self.output_path)
        self.assertTrue(zipfile.is_zipfile(self.output_path))
        self.assertEqual(self._input_hash(), before)
        self.assertEqual(self._leftover_tmp_dirs(), [])

    def test_destination_created_by_another_program_during_run_is_not_clobbered(self):
        # Simulates a second program creating the real destination path
        # while the MuseScore engine (this fake engine) is still running -
        # a TOCTOU race on publish, not caught by the upfront exists() check.
        engine = _write_fake_engine(
            self.tmp.name,
            "fake_mscore_racy",
            FAKE_ENGINE_CREATES_DESTINATION_DURING_RUN,
            dest=self.output_path,
        )
        before = self._input_hash()

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.output_path, engine)
        self.assertIn("existiert bereits", str(ctx.exception))

        with open(self.output_path, "rb") as fh:
            self.assertEqual(fh.read(), b"created concurrently by another program")
        self.assertEqual(self._input_hash(), before, "input MusicXML must not be modified")
        self.assertEqual(self._leftover_tmp_dirs(), [])

    def test_output_without_mscz_suffix_is_rejected(self):
        bad_output = os.path.join(self.tmp.name, "out.zip")
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok5", FAKE_ENGINE_SUCCESS)

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, bad_output, engine)
        self.assertIn(".mscz", str(ctx.exception))
        self.assertFalse(os.path.exists(bad_output))

    def test_overwrite_cannot_replace_the_input_file_itself(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok6", FAKE_ENGINE_SUCCESS)
        before = self._input_hash()

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, self.input_path, engine, overwrite=True)
        self.assertIn("identisch mit der MusicXML-Eingabedatei", str(ctx.exception))
        self.assertEqual(self._input_hash(), before)

    def test_missing_destination_folder_raises_clear_error(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_ok7", FAKE_ENGINE_SUCCESS)
        missing_dir_output = os.path.join(self.tmp.name, "no-such-dir", "out.mscz")

        with self.assertRaises(mscz.MsczExportError) as ctx:
            mscz.export_mscz(self.input_path, missing_dir_output, engine)
        self.assertIn("Zielordner nicht gefunden", str(ctx.exception))


class MainCLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.input_path = os.path.join(self.tmp.name, "in.musicxml")
        with open(self.input_path, "w", encoding="utf-8") as fh:
            fh.write(MINIMAL_MUSICXML)
        self.output_path = os.path.join(self.tmp.name, "out.mscz")

    def test_cli_success(self):
        engine = _write_fake_engine(self.tmp.name, "fake_mscore_cli_ok", FAKE_ENGINE_SUCCESS)
        exit_code = mscz.main([self.input_path, self.output_path, "--musescore", engine])
        self.assertEqual(exit_code, 0)
        self.assertTrue(zipfile.is_zipfile(self.output_path))

    def test_cli_reports_missing_engine_with_nonzero_exit(self):
        missing = os.path.join(self.tmp.name, "does-not-exist")
        exit_code = mscz.main([self.input_path, self.output_path, "--musescore", missing])
        self.assertEqual(exit_code, 1)


if __name__ == "__main__":
    unittest.main()
