# ScorePilot – experimental export core

ScorePilot is a personal open-source project by Martin Epp. Its long-term goal is to turn legitimately accessible sheet-music PDFs into editable MusicXML and MuseScore projects using local processing.

**This first alpha is the export and validation core, not a finished PDF recognition application.** It does not contain original test scores, extracted score images, proprietary reference templates, or the private development history. Recognition assets are being reviewed separately. No accuracy or feature-completeness claims are made.

## What works in this snapshot

- A validated neutral JSON score model and MusicXML export, including rhythm, staves, voices and lyric metadata.
- Helpers for candidate deduplication, rhythm evidence, and adapting locally supplied reviewed score data.
- Optional native MSCZ export through a separately installed local MuseScore CLI. Its regression tests use a test double; they do not prove native-engine compatibility on every system.

## Quick start

Python 3.14 was used for the development checks. The core uses Python's standard library. Optional tests use pytest; MuseScore is not bundled.

```sh
python3 -m venv .venv
# Activate the virtual environment appropriate for your OS.
python -m pip install -r requirements-dev.txt
python -m pytest -q
python musicxml_export.py examples/basic-exercise.json output.musicxml
```

For a local, already-installed MuseScore executable:

```sh
python mscz_export.py output.musicxml output.mscz --musescore /path/to/musescore
```

Use a new output filename to protect existing work. No internet connection is needed for processing the example. Only use scores you have permission to process. The example is a basic synthetic exercise, not a transcription of a composition.

## Roadmap

1. Keep export validation and regression tests reproducible.
2. Replace or clear recognition reference assets and build a public synthetic test set.
3. Integrate and independently evaluate the PDF recognition workflow.
4. Improve editable layout and uncertainty reporting before declaring a stable release.

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Released under [GNU AGPL v3.0 only](LICENSE).

## Commercial licensing

The public export core remains available under AGPL-3.0-only, with all rights granted by that license, including compliant commercial use and redistribution. Martin Epp may separately negotiate alternative commercial licensing for code for which he holds the necessary rights, including integrations that cannot comply with AGPL. No separate commercial license or fee is required for use that complies with AGPL. Alternative terms are not automatically granted; they must be agreed individually with the rights holder.
