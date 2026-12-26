# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Conservative note candidate deduplication."""

import json
from collections import defaultdict
from copy import deepcopy


def inspect_candidates(notes, tolerance=4):
    groups = defaultdict(list)

    for index, note in enumerate(notes):
        key = (
            note.get("staff"),
            note.get("measure"),
            note.get("pitch"),
        )
        groups[key].append((index, note))

    conflicts = []

    for entries in groups.values():
        for position, (i, a) in enumerate(entries):
            for j, b in entries[position + 1:]:
                if not all(
                    isinstance(n.get(axis), (int, float))
                    for n in (a, b)
                    for axis in ("x", "y")
                ):
                    continue

                dx = abs(a["x"] - b["x"])
                dy = abs(a["y"] - b["y"])

                if dx > tolerance or dy > tolerance:
                    continue

                conflicts.append({
                    "ids": [i + 1, j + 1],
                    "staff": a.get("staff"),
                    "measure": a.get("measure"),
                    "pitch": a.get("pitch"),
                    "distance": [dx, dy],
                    "identical": a == b,
                    "voices": [
                        a.get("voice"),
                        b.get("voice")
                    ],
                    "durations": [
                        a.get("duration"),
                        b.get("duration")
                    ],
                    "stems": [
                        a.get("stem_id"),
                        b.get("stem_id")
                    ],
                    "review_required": a != b,
                })

    return conflicts


def deduplicate_exact(notes, protected_ids=()):
    protected = set(protected_ids)
    groups = defaultdict(list)

    for index, note in enumerate(notes, 1):
        if any(note.get(key) is None for key in (
            "x", "y", "staff", "measure", "pitch",
            "voice", "duration", "stem_id"
        )):
            continue

        if note.get("voice") == "Unklar":
            continue

        if note.get("duration") == "Unklar":
            continue

        key = json.dumps(
            note,
            sort_keys=True,
            ensure_ascii=False
        )
        groups[key].append(index)

    removed = {}

    for ids in groups.values():
        if len(ids) < 2:
            continue

        protected_group = [
            i for i in ids if i in protected
        ]

        if protected_group:
            continue

        for index in ids[1:]:
            removed[index] = ids[0]

    result = [
        deepcopy(note)
        for index, note in enumerate(notes, 1)
        if index not in removed
    ]

    return result, removed
