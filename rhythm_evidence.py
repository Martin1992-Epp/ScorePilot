# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Conservative rhythm evidence for shared note stems."""

from collections import defaultdict
from copy import deepcopy
from fractions import Fraction


def duration_value(value):
    try:
        result = Fraction(str(value))
        return result if result > 0 else None
    except (ValueError, TypeError, ZeroDivisionError):
        return None


def shared_stem_groups(notes):
    groups = defaultdict(list)

    for index, note in enumerate(notes):
        stem = note.get("stem_id")

        if not isinstance(stem, (tuple, list)) or len(stem) != 5:
            continue

        key = (
            note.get("staff"),
            note.get("measure"),
            tuple(stem),
        )

        groups[key].append(index)

    return [
        indices for indices in groups.values()
        if len(indices) > 1
    ]


def inspect_rhythm_evidence(notes):
    result = deepcopy(notes)
    conflicts = []

    for indices in shared_stem_groups(result):
        durations = {
            duration_value(result[i].get("duration"))
            for i in indices
        }

        if len(durations) == 1 and None not in durations:
            continue

        candidates = sorted(
            str(value)
            for value in durations
            if value is not None
        )

        conflict = {
            "note_indices": indices,
            "staff": result[indices[0]].get("staff"),
            "measure": result[indices[0]].get("measure"),
            "duration_candidates": candidates,
            "review_required": True,
        }

        conflicts.append(conflict)

        for index in indices:
            result[index]["rhythm_review_required"] = True
            result[index]["rhythm_duration_candidates"] = candidates

    return result, conflicts
