"""Validation du programme selon ce que sait faire le radiateur (ProgramSpec)."""

import pytest

from custom_components.cozybox.models import (
    DAYS,
    ProgramLevel,
    ProgramSpec,
    TimeSlot,
    WeekSchedule,
    merge_slots,
)

NEO = ProgramSpec(
    levels=(ProgramLevel("day", "Jour", True), ProgramLevel("away", "Absence", True), ProgramLevel("night", "Nuit", True)),
    max_per_day=8,
    step_minutes=15,
    min_gap_minutes=60,
)


FULL_DAY = (TimeSlot("00:00", "07:30", "night"), TimeSlot("07:30", "22:30", "day"), TimeSlot("22:30", "24:00", "night"))


def test_levels_spec_needs_the_whole_day_covered():
    full = {d: FULL_DAY for d in DAYS}
    WeekSchedule(full).validate(NEO)
    with pytest.raises(ValueError, match="couverte"):
        WeekSchedule({**full, "monday": (TimeSlot("07:30", "22:30", "day"),)}).validate(NEO)
    with pytest.raises(ValueError, match="sans trou"):
        WeekSchedule({**full, "monday": (TimeSlot("00:00", "07:00", "night"), TimeSlot("08:00", "24:00", "day"))}).validate(NEO)


def test_levels_spec_counts_transitions_after_merging_and_checks_minimum_gap():
    full = {d: FULL_DAY for d in DAYS}
    split = (TimeSlot("00:00", "12:00", "day"), TimeSlot("12:00", "24:00", "day"))  # fusionnées : 1 plage
    WeekSchedule({**full, "monday": split}).validate(NEO)
    assert merge_slots(split) == [TimeSlot("00:00", "24:00", "day")]
    short = (TimeSlot("00:00", "08:00", "night"), TimeSlot("08:00", "08:30", "away"), TimeSlot("08:30", "24:00", "day"))
    with pytest.raises(ValueError, match="60 minutes"):
        WeekSchedule({**full, "monday": short}).validate(NEO)
    zigzag = tuple(TimeSlot(f"{h:02d}:00", f"{h + 1:02d}:00", "day" if h % 2 else "away") for h in range(0, 10))
    with pytest.raises(ValueError, match="8 plages"):
        WeekSchedule({**full, "monday": zigzag + (TimeSlot("10:00", "24:00", "night"),)}).validate(NEO)


def test_levels_step_and_unknown_level():
    full = {d: FULL_DAY for d in DAYS}
    with pytest.raises(ValueError, match="15 minutes"):
        WeekSchedule({**full, "monday": (TimeSlot("00:00", "07:10", "night"), TimeSlot("07:10", "24:00", "day"))}).validate(NEO)
    with pytest.raises(ValueError, match="inconnu"):
        WeekSchedule({**full, "monday": (TimeSlot("00:00", "24:00", "inconnu"),)}).validate(NEO)
