# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Optional native .mscz export via a local MuseScore CLI binary.

Takes an existing, already-produced MusicXML file (e.g. the output of
musicxml_export.py) and converts it to .mscz by invoking a MuseScore
executable the caller points to explicitly. This module does not look up
MuseScore on PATH, does not install or download anything, and never shells
out through a shell (subprocess is always called with an argument list,
shell=False). It makes no claim about matching any particular source page
count - it only converts the MusicXML it is given.

Safety properties:
  - The MusicXML input is only ever read, never opened for writing.
  - The .mscz is first rendered into a private temporary directory created
    under the requested output's *parent directory*, using the real target
    file name (so the path still ends in ".mscz" - MuseScore picks its
    export format from the output path's extension). The result is only
    published after the engine exited with code 0 and the result plausibly
    looks like a MuseScore zip container (a real ZIP with at least one
    .mscx entry inside).
  - Publishing is atomic and, by default, never overwrites: without
    overwrite=True the temp file is published with os.link() (hard link),
    which fails with a clear error if the destination already exists -
    including if another program created it only *during* the MuseScore
    run. With overwrite=True, publishing uses os.replace() instead, which
    atomically replaces whatever is at the destination.
  - The destination path is validated to end in ".mscz" and to not resolve
    to the same file as the MusicXML input, so an explicit overwrite can
    never clobber the source.
  - An existing destination file is left untouched unless overwrite=True
    is passed explicitly.
  - The engine call is bounded by an explicit timeout.

CLI usage:
    python3 mscz_export.py input.musicxml output.mscz --musescore /path/to/mscore
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 30.0


class MsczExportError(RuntimeError):
    """Raised when the MuseScore engine is missing, unusable, times out,
    exits with an error, or produces a result that is not a plausible
    .mscz container. Never raised for problems in the MusicXML content
    itself - that is musicxml_export's responsibility."""


def _check_engine(musescore_path: str) -> Path:
    engine = Path(musescore_path)
    if engine.is_dir() and engine.suffix.casefold() == ".app":
        import plistlib
        try:
            with (engine / "Contents" / "Info.plist").open("rb") as source:
                name = plistlib.load(source)["CFBundleExecutable"]
            if not isinstance(name, str) or name in ("", ".", "..") or "/" in name:
                raise ValueError("Ungültiger Programmname")
            root = (engine / "Contents" / "MacOS").resolve()
            executable = root / name
            if executable.resolve().parent != root:
                raise ValueError("Programmdatei liegt außerhalb des Pakets")
            engine = executable
        except (OSError, KeyError, ValueError, TypeError, plistlib.InvalidFileException) as exc:
            raise MsczExportError("Das gewählte MuseScore-App-Paket enthält keine gültige Programmdatei.") from exc
    if not engine.is_file():
        raise MsczExportError(
            f"MuseScore-Engine nicht gefunden unter {musescore_path!r}. Es wird "
            "nichts heruntergeladen oder installiert - bitte den expliziten Pfad "
            "zu einer lokal vorhandenen MuseScore-Binärdatei angeben."
        )
    if not os.access(engine, os.X_OK):
        raise MsczExportError(
            f"MuseScore-Engine unter {musescore_path!r} ist nicht ausführbar."
        )
    return engine


def _check_input(musicxml_path: str) -> Path:
    source = Path(musicxml_path)
    if not source.is_file():
        raise MsczExportError(f"MusicXML-Eingabedatei nicht gefunden: {musicxml_path!r}.")
    return source


def _looks_like_mscz(path: Path) -> bool:
    """Plausibility check only: a real ZIP container with at least one
    .mscx entry inside. This does not validate musical content."""
    if not path.is_file() or path.stat().st_size == 0:
        return False
    if not zipfile.is_zipfile(path):
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    except zipfile.BadZipFile:
        return False
    return any(name.endswith(".mscx") for name in names)


def export_mscz(
    musicxml_path: str,
    output_path: str,
    musescore_path: str,
    *,
    overwrite: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> str:
    """Convert an existing MusicXML file to .mscz using a local MuseScore
    CLI binary at an explicit path. Returns the final output path on
    success, otherwise raises MsczExportError with a specific reason."""
    engine = _check_engine(musescore_path)
    source = _check_input(musicxml_path)

    destination = Path(output_path)
    if destination.resolve() == source.resolve():
        raise MsczExportError(
            f"Zielpfad {output_path!r} ist identisch mit der MusicXML-Eingabedatei - "
            "das wuerde die Eingabe ersetzen."
        )

    if destination.suffix.lower() != ".mscz":
        raise MsczExportError(
            f"Zielpfad {output_path!r} hat keine .mscz-Endung. MuseScore erkennt das "
            "Ausgabeformat anhand der Dateiendung, daher muss das Ziel auf .mscz enden."
        )

    if destination.exists() and not overwrite:
        raise MsczExportError(
            f"Zieldatei existiert bereits: {output_path!r}. Zum Ueberschreiben muss "
            "overwrite=True explizit gesetzt werden."
        )

    try:
        tmp_dir = tempfile.mkdtemp(prefix=".mscz_export-", dir=str(destination.parent))
    except FileNotFoundError as exc:
        raise MsczExportError(
            f"Zielordner nicht gefunden: {str(destination.parent)!r}."
        ) from exc

    # Real ".mscz" name inside a private temp dir on the destination's own
    # volume: MuseScore picks its export format from this extension, and
    # os.link() below requires source and destination on the same filesystem.
    tmp_path = Path(tmp_dir) / destination.name
    try:
        try:
            result = subprocess.run(
                [str(engine), "-o", str(tmp_path), str(source)],
                capture_output=True,
                timeout=timeout,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise MsczExportError(
                f"MuseScore-Engine hat nach {timeout}s nicht reagiert (Timeout)."
            ) from exc
        except OSError as exc:
            raise MsczExportError(
                f"MuseScore-Engine konnte nicht gestartet werden: {exc}."
            ) from exc

        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise MsczExportError(
                f"MuseScore-Engine beendete sich mit Fehlercode {result.returncode}: "
                f"{stderr or '(keine Fehlerausgabe)'}"
            )

        if not _looks_like_mscz(tmp_path):
            raise MsczExportError(
                "MuseScore-Engine lief durch, aber das Ergebnis ist kein plausibler "
                ".mscz-Container (kein gueltiges ZIP mit .mscx-Eintrag)."
            )

        if overwrite:
            os.replace(tmp_path, destination)
        else:
            try:
                os.link(tmp_path, destination)
            except FileExistsError as exc:
                raise MsczExportError(
                    f"Zieldatei existiert bereits: {output_path!r}. Vermutlich hat ein "
                    "anderes Programm die Datei waehrend der Konvertierung angelegt. "
                    "Zum Ueberschreiben muss overwrite=True explizit gesetzt werden."
                ) from exc

        return str(destination)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Optionaler nativer .mscz-Export aus einer vorhandenen MusicXML-Datei "
            "ueber eine lokale MuseScore-CLI-Binärdatei. Kein Download, keine "
            "Installation, kein Shell-Aufruf."
        )
    )
    parser.add_argument("musicxml", help="Pfad zur vorhandenen MusicXML-Eingabedatei")
    parser.add_argument("output", help="Pfad zur zu schreibenden .mscz-Datei")
    parser.add_argument(
        "--musescore", required=True, help="Expliziter Pfad zur lokalen MuseScore-Binärdatei"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Vorhandene Zieldatei ueberschreiben"
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="Timeout in Sekunden"
    )
    args = parser.parse_args(argv)

    try:
        written = export_mscz(
            args.musicxml,
            args.output,
            args.musescore,
            overwrite=args.overwrite,
            timeout=args.timeout,
        )
    except MsczExportError as exc:
        print(f"MSCZ-Export abgelehnt: {exc}", file=sys.stderr)
        return 1

    print(written)
    return 0


if __name__ == "__main__":
    sys.exit(main())
