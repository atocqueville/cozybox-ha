"""Modèle normalisé d'un radiateur, indépendant du backend.

Home Assistant ne voit que ces types. Le backend traduit son vocabulaire (capacités de l'API de l'app
Cozytouch) vers celui-ci.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class PilotMode(StrEnum):
    """Mode de pilotage du radiateur."""

    MANUAL = "manual"  # consigne fixe choisie à la main
    AUTO = "auto"  # mode « auto » du radiateur (programmation adaptative)
    PROGRAM = "program"  # programme hebdomadaire mémorisé dans le radiateur
    EXTERNAL = "external"  # programme piloté de l'extérieur (box / application)
    OFF = "off"  # arrêt


# Modes où la consigne affichée suit un programme et non un niveau fixe.
SCHEDULED_MODES = frozenset({PilotMode.AUTO, PilotMode.PROGRAM, PilotMode.EXTERNAL})


class Capability(StrEnum):
    """Ce qu'un radiateur sait faire, d'après les commandes qu'il déclare.

    Une capacité déclarée n'est pas une capacité validée : voir les expériences de commandes.
    """

    SET_TARGET_TEMPERATURE = "set_target_temperature"
    SET_PILOT_MODE = "set_pilot_mode"
    SCHEDULE = "schedule"  # programme hebdomadaire lisible et modifiable
    NATIVE_HOLIDAY = "native_holiday"  # absence gérée par le radiateur lui-même (date de fin comprise)
    LEVEL_TEMPERATURES = "level_temperatures"  # températures des niveaux du programme réglables
    OPTIONS = "options"  # réglages à bascule (présence, fenêtre ouverte...)


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
DAY_MINUTES = 24 * 60


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


@dataclass(frozen=True, slots=True)
class ProgramLevel:
    """Un niveau du programme (présence jour, absence...). Sa température est dans l'état."""

    key: str
    label: str
    temperature_editable: bool = False


@dataclass(frozen=True, slots=True)
class ProgramSpec:
    """Ce que le programme d'un radiateur sait faire. Les cartes s'y adaptent.

    La journée est entièrement couverte par des plages consécutives de niveaux. `max_per_day` = nombre de
    transitions (plages après fusion).
    """

    levels: tuple[ProgramLevel, ...]
    max_per_day: int
    step_minutes: int
    min_gap_minutes: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "levels": [{"key": x.key, "label": x.label, "temperature_editable": x.temperature_editable} for x in self.levels],
            "max_per_day": self.max_per_day,
            "step_minutes": self.step_minutes,
            "min_gap_minutes": self.min_gap_minutes,
        }


@dataclass(frozen=True, slots=True)
class TimeSlot:
    """Plage `HH:MM` -> `HH:MM` d'un niveau du programme."""

    start: str
    end: str
    level: str


@dataclass(frozen=True, slots=True)
class WeekSchedule:
    """Programme hebdomadaire : plages de chaque jour."""

    days: Mapping[str, tuple[TimeSlot, ...]]

    def validate(self, spec: ProgramSpec) -> None:
        """Lève ValueError si le programme n'est pas acceptable par le radiateur."""
        if set(self.days) != set(DAYS):
            raise ValueError("Le programme doit contenir les sept jours.")
        keys = {level.key for level in spec.levels}
        for day, slots in self.days.items():
            previous_end = 0
            ordered = sorted(slots, key=lambda x: _minutes(x.start))
            for slot in ordered:
                start, end = _minutes(slot.start), _minutes(slot.end)
                if slot.level not in keys:
                    raise ValueError(f"{day} : niveau inconnu « {slot.level} ».")
                if start % spec.step_minutes or end % spec.step_minutes:
                    raise ValueError(f"{day} : les heures doivent tomber sur des pas de {spec.step_minutes} minutes.")
                if not 0 <= start < end <= DAY_MINUTES:
                    raise ValueError(f"{day} : plage {slot.start}-{slot.end} invalide.")
                if start < previous_end:
                    raise ValueError(f"{day} : des plages se chevauchent.")
                if start != previous_end:
                    raise ValueError(f"{day} : la journée doit être couverte sans trou.")
                previous_end = end
            if not ordered or previous_end != DAY_MINUTES:
                raise ValueError(f"{day} : la journée doit être couverte de 00:00 à 24:00.")
            merged = merge_slots(ordered)
            if len(merged) > spec.max_per_day:
                raise ValueError(f"{day} : {spec.max_per_day} plages au maximum.")
            if spec.min_gap_minutes and len(merged) > 2:
                for slot in merged[1:-1]:
                    if _minutes(slot.end) - _minutes(slot.start) < spec.min_gap_minutes:
                        raise ValueError(f"{day} : {spec.min_gap_minutes} minutes au moins entre deux changements.")


def merge_slots(slots: list[TimeSlot] | tuple[TimeSlot, ...]) -> list[TimeSlot]:
    """Fusionne les plages contiguës de même niveau (ce que le radiateur voit comme une seule)."""
    merged: list[TimeSlot] = []
    for slot in sorted(slots, key=lambda x: _minutes(x.start)):
        if merged and merged[-1].level == slot.level and merged[-1].end == slot.start:
            merged[-1] = TimeSlot(merged[-1].start, slot.end, slot.level)
        else:
            merged.append(slot)
    return merged


@dataclass(frozen=True, slots=True)
class Radiator:
    """Description statique d'un radiateur."""

    # Identifiant stable (ex. « ga-28652458 » : identifiant de la pièce dans l'API de l'app).
    id: str
    name: str
    protocol: str
    manufacturer: str | None = None
    model: str | None = None
    firmware: str | None = None
    power_w: int | None = None
    capabilities: frozenset[Capability] = frozenset()
    program: ProgramSpec | None = None  # ce que sait faire son programme (None : pas de programme)


@dataclass(frozen=True, slots=True)
class RadiatorState:
    """État instantané d'un radiateur. `None` = le radiateur ne le dit pas."""

    available: bool
    pilot_mode: PilotMode | None = None
    target_temperature: float | None = None
    current_temperature: float | None = None
    min_temperature: float | None = None
    max_temperature: float | None = None
    heating: bool | None = None
    schedule: WeekSchedule | None = None
    # Température de chaque niveau du programme (présence jour, absence, présence nuit).
    level_temperatures: Mapping[str, float] = field(default_factory=dict)
    # Fin des vacances gérées par le radiateur lui-même (None : pas d'absence en cours).
    holiday_until: datetime | None = None
    # Réglages à bascule exposés par le radiateur (présence, fenêtre ouverte...) : nom -> actif.
    options: Mapping[str, bool] = field(default_factory=dict)
    # États bruts du backend, pour les diagnostics et les expériences. Exclus de l'égalité.
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)
