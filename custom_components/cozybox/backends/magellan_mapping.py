"""Traduction entre l'API de l'app Cozytouch (« magellan ») et le modèle normalisé. Fonctions pures.

Cette API décrit chaque appareil par une liste de CAPACITÉS numérotées `{capabilityId, value}` (valeurs
toujours en texte). Un radiateur Zigbee (Divali Neo derrière la CozyBox) y est une PIÈCE (`ROOM_n`) qui porte
tout le pilotage, plus un appareil enfant presque vide (le radiateur, `THZONE_n`).

Ce qui suit vient des mesures faites sur un Divali Neo réel (outil `tools/magellan_experiment.py`) :
« validé » = essayé et vérifié sur le radiateur ; « supposé » = déduit du nom de la capacité.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from ..models import (
    DAYS,
    Capability,
    PilotMode,
    ProgramLevel,
    ProgramSpec,
    Radiator,
    RadiatorState,
    TimeSlot,
    WeekSchedule,
    merge_slots,
)

# --- capacités de la pièce
C_OP_MODE = 7  # ROOM1_SystemOperatingMode : 0 arrêt, 1 auto, 4 chauffage (arrêt validé sur le Bureau : 7 à 0 éteint, retour 7 à 4)
C_SETPOINT = 40  # ROOM1_SystemHeatSetpoint : consigne (manuel : écrite ; programme : celle de la plage)
C_AMBIENT = 117  # température mesurée
C_HEATING = 153  # ROOM1_HeatCoolOnGoing : le radiateur chauffe (validé : suit la chauffe)
C_NAME = 154  # ROOM1_Name
C_MIN_SETPOINT = 160
C_MAX_SETPOINT = 161
C_AWAY_HEATING = 172  # HOME_AwayHeating : température d'absence (7 °C sur le radiateur observé)
C_SETPOINT_MODE = 184  # 0 manuel, 1 programme, 2 auto, 4 programme éteint (0 et 1 validés)
C_AWAY_DATE = 100260  # ROOM_DateAway : [début, fin] en secondes Unix
C_AWAY_STATUS = 100261  # 0 désactivée, 1 activée, 2 planifiée (0 et 1 validés, fin automatique validée)
C_LEVEL_TEMPS = {"presence_day": 100198, "absence": 100196, "presence_night": 100197}  # [température, 0]
LEVEL_IDS = {"presence_day": 1, "absence": 2, "presence_night": 3}  # état d'une transition (validé : mercredi)
LEVEL_KEYS = {v: k for k, v in LEVEL_IDS.items()}
DAY_CAPS = {  # ROOM_OccupancyScheduleXxx : 10 paires [minutes depuis minuit, état], complétées par [0, 0]
    "monday": 100334, "tuesday": 100335, "wednesday": 100336, "thursday": 100337,
    "friday": 100338, "saturday": 100339, "sunday": 100341,
}
OPTION_CAPS = {  # réglages 0/1 ; seul « occupancy_reaction » est CONFIRMÉ (diff avec l'app), les autres par leur nom
    "occupancy_reaction": 100103,
    "open_window_detection": 104050,
    "schedule_learning": 100102,
    "heating_anticipation": 100450,
}
C_CHILD_POWER = 104025  # THZONE_pwrElecMax (W), sur l'appareil enfant
SCHEDULE_ROWS = 10  # paires par jour dans la capacité (8 transitions utilisables d'après la pièce)

NEO_PROGRAM_SPEC = ProgramSpec(
    levels=(
        ProgramLevel("presence_day", "Présence jour", temperature_editable=True),
        ProgramLevel("absence", "Absence", temperature_editable=True),
        ProgramLevel("presence_night", "Présence nuit", temperature_editable=True),
    ),
    max_per_day=8,  # ROOM_MaxDailyTransitions (306)
    step_minutes=15,  # ROOM_TransitionDelayStep (295)
    min_gap_minutes=60,  # ROOM_MinTimeBetweenTransitions (296)
)

DEFAULT_MAX_TEMPERATURE = 28.0
MIN_TEMPERATURE = 7.0


def capabilities_of(device: Mapping[str, Any]) -> dict[int, Any]:
    return {int(c["capabilityId"]): c["value"] for c in device.get("capabilities", [])}


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def is_room(device: Mapping[str, Any]) -> bool:
    """Une pièce pilotable = un appareil qui porte le programme hebdomadaire."""
    return DAY_CAPS["monday"] in capabilities_of(device)


def radiator_id(room: Mapping[str, Any]) -> str:
    return f"ga-{room['deviceId']}"


def children_of(room: Mapping[str, Any], devices: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Appareils radiateur de la pièce : même box, nommés dans le tag `iothubChildrenIds`."""
    names: set[str] = set()
    for tag in room.get("tags") or []:
        if tag.get("label") == "iothubChildrenIds":
            names |= {n.strip() for n in str(tag.get("value", "")).split(",") if n.strip()}
    return [
        d for d in devices
        if d["deviceId"] != room["deviceId"] and d.get("masterDeviceId") == room.get("masterDeviceId") and d.get("name") in names
    ]


def describe_radiator(room: Mapping[str, Any], children: list[Mapping[str, Any]]) -> Radiator:
    caps = capabilities_of(room)
    child = children[0] if children else {}
    power = _float(capabilities_of(child).get(C_CHILD_POWER)) if child else None
    return Radiator(
        id=radiator_id(room),
        name=str(caps.get(C_NAME) or room.get("customName") or room.get("name")),
        protocol="zigbee",
        manufacturer="Atlantic",
        model=child.get("longName"),
        power_w=int(power) if power else None,
        capabilities=frozenset({
            Capability.SET_TARGET_TEMPERATURE,
            Capability.SET_PILOT_MODE,
            Capability.SCHEDULE,
            Capability.NATIVE_HOLIDAY,
            Capability.LEVEL_TEMPERATURES,
            Capability.OPTIONS,
        }),
        program=NEO_PROGRAM_SPEC,
    )


# --- programme : transitions [minutes, état] <-> plages couvrant toute la journée


def _hhmm(minutes: int) -> str:
    return "24:00" if minutes >= 24 * 60 else f"{minutes // 60:02d}:{minutes % 60:02d}"


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _transitions(value: Any) -> list[tuple[int, int]] | None:
    rows = _json(value)
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            return None
        minutes, level = int(row[0]), int(row[1])
        if level != 0:  # [0, 0] = ligne vide
            out.append((minutes, level))
    return sorted(out)


def parse_schedule(caps: Mapping[int, Any]) -> WeekSchedule | None:
    """Plages de chaque jour. Avant la 1re transition d'un jour s'applique l'état de la dernière de la veille."""
    per_day: dict[str, list[tuple[int, int]]] = {}
    for day in DAYS:
        rows = _transitions(caps.get(DAY_CAPS[day]))
        if rows is None:
            return None
        per_day[day] = rows
    last: dict[str, int | None] = {day: (per_day[day][-1][1] if per_day[day] else None) for day in DAYS}
    for _ in range(len(DAYS)):  # un jour sans transition prolonge l'état de la veille
        for i, day in enumerate(DAYS):
            if last[day] is None:
                last[day] = last[DAYS[i - 1]]
    if any(v is None for v in last.values()):
        return None
    days: dict[str, tuple[TimeSlot, ...]] = {}
    for i, day in enumerate(DAYS):
        rows = per_day[day]
        previous = last[DAYS[i - 1]]
        starts = [(0, previous)] if not rows or rows[0][0] > 0 else []
        starts += rows
        slots = []
        for k, (start, level) in enumerate(starts):
            end = starts[k + 1][0] if k + 1 < len(starts) else 24 * 60
            if level in LEVEL_KEYS and end > start:
                slots.append(TimeSlot(_hhmm(start), _hhmm(end), LEVEL_KEYS[level]))
        days[day] = tuple(slots)
    return WeekSchedule(days)


def schedule_to_capabilities(schedule: WeekSchedule) -> dict[int, str]:
    """Une écriture par jour. Les plages contiguës de même état sont fusionnées.

    Le radiateur prolonge l'état de la veille avant la 1re transition d'un jour : la ligne à 00:00 n'est écrite
    que si l'état de début de journée diffère de celui de la fin de la veille (comme à la lecture).
    """
    schedule.validate(NEO_PROGRAM_SPEC)
    merged = {day: merge_slots(schedule.days[day]) for day in DAYS}
    out: dict[int, str] = {}
    for i, day in enumerate(DAYS):
        slots = merged[day]
        previous_last = merged[DAYS[i - 1]][-1].level
        rows = [[_minutes(s.start), LEVEL_IDS[s.level]] for s in slots]
        if rows and rows[0][0] == 0 and slots[0].level == previous_last:
            rows = rows[1:]
        rows += [[0, 0]] * (SCHEDULE_ROWS - len(rows))
        out[DAY_CAPS[day]] = json.dumps(rows, separators=(",", ":"))
    return out


def changed_days(schedule: WeekSchedule, caps: Mapping[int, Any]) -> dict[int, str]:
    """Seulement les jours dont l'écriture diffère de ce que le radiateur contient."""
    wanted = schedule_to_capabilities(schedule)
    return {cap: value for cap, value in wanted.items() if _json(caps.get(cap)) != _json(value)}


# --- état


def level_temperatures(caps: Mapping[int, Any]) -> dict[str, float]:
    out = {}
    for key, cap in C_LEVEL_TEMPS.items():
        pair = _json(caps.get(cap))
        if isinstance(pair, list) and pair and (temperature := _float(pair[0])) is not None:
            out[key] = temperature
    return out


def holiday_until(caps: Mapping[int, Any], now: datetime) -> datetime | None:
    """Fin de l'absence en cours (activée, ou planifiée et commencée), sinon None."""
    status = _float(caps.get(C_AWAY_STATUS))
    window = _json(caps.get(C_AWAY_DATE))
    if status not in (1.0, 2.0) or not isinstance(window, list) or len(window) != 2:
        return None
    start, end = int(window[0]), int(window[1])
    moment = now.timestamp()
    if end <= moment or (status == 2.0 and start > moment):
        return None
    return datetime.fromtimestamp(end, tz=UTC).astimezone(now.tzinfo)


def parse_pilot_mode(caps: Mapping[int, Any]) -> PilotMode | None:
    if _float(caps.get(C_OP_MODE)) == 0:
        return PilotMode.OFF
    mode = _float(caps.get(C_SETPOINT_MODE))
    return {0.0: PilotMode.MANUAL, 1.0: PilotMode.PROGRAM, 2.0: PilotMode.AUTO, 4.0: PilotMode.OFF}.get(mode)


def _reachable(device: Mapping[str, Any]) -> bool:
    """Appareil joignable d'après l'API. Un indicateur jamais renseigné (horodatage 0) n'est pas un « hors ligne » :
    observé sur une chambre rattachée à la Cozybox, pilotée normalement par l'app, dont `isAvailable` restait à
    False avec un horodatage à 0 alors que ses mesures évoluaient."""
    if device.get("isAvailable", True):
        return True
    return not device.get("isAvailableTimestamp")


def build_state(room: Mapping[str, Any], children: list[Mapping[str, Any]], now: datetime) -> RadiatorState:
    caps = capabilities_of(room)
    pilot_mode = parse_pilot_mode(caps)
    until = holiday_until(caps, now)
    levels = level_temperatures(caps)
    # Pendant l'absence l'API garde la consigne de la plage : la vraie cible est la température d'absence (validé).
    # Hors manuel, la consigne exposée est celle de la PLAGE : la réaction à la présence peut la relever sur l'écran.
    if until is not None:
        target = _float(caps.get(C_AWAY_HEATING))
    elif pilot_mode is PilotMode.OFF:
        target = None
    else:
        target = _float(caps.get(C_SETPOINT))
    options = {name: str(caps.get(cap)) == "1" for name, cap in OPTION_CAPS.items() if cap in caps}
    heating = caps.get(C_HEATING)
    available = _reachable(room) and all(_reachable(c) for c in children)
    return RadiatorState(
        available=available,
        pilot_mode=pilot_mode,
        target_temperature=target,
        current_temperature=_float(caps.get(C_AMBIENT)),
        min_temperature=_float(caps.get(C_MIN_SETPOINT)) or MIN_TEMPERATURE,
        max_temperature=_float(caps.get(C_MAX_SETPOINT)) or DEFAULT_MAX_TEMPERATURE,
        heating=None if heating is None else str(heating) == "1",
        schedule=parse_schedule(caps),
        level_temperatures=levels,
        holiday_until=until,
        options=options,
        raw={str(k): v for k, v in caps.items()},
    )


# --- commandes : listes d'écritures (capacité, valeur texte), exécutées dans l'ordre


def writes_for_pilot_mode(mode: PilotMode, *, leaving_off: bool) -> list[tuple[int, str]]:
    """Manuel = 184 à 0, programme = 184 à 1 (validés). L'arrêt (7 à 0) puis le retour (7 à 4) sont validés."""
    if mode is PilotMode.OFF:
        return [(C_OP_MODE, "0")]
    writes = [(C_OP_MODE, "4")] if leaving_off else []
    setpoint_mode = {PilotMode.MANUAL: "0", PilotMode.PROGRAM: "1", PilotMode.AUTO: "2"}.get(mode)
    if setpoint_mode is None:
        raise ValueError(f"Mode {mode} non pris en charge.")
    return writes + [(C_SETPOINT_MODE, setpoint_mode)]


def write_for_target(temperature: float) -> tuple[int, str]:
    return (C_SETPOINT, f"{temperature:.1f}")


def write_for_level_temperature(level: str, temperature: float, current: Any) -> tuple[int, str]:
    """Format observé : [température, 0] ; le 2e élément est conservé tel quel. Écriture validée sur le Bureau."""
    pair = _json(current)
    second = pair[1] if isinstance(pair, list) and len(pair) == 2 else 0
    return (C_LEVEL_TEMPS[level], json.dumps([temperature, second], separators=(",", ":")))


def writes_for_holiday(start: datetime, end: datetime) -> list[tuple[int, str]]:
    return [(C_AWAY_DATE, f"[{int(start.timestamp())},{int(end.timestamp())}]"), (C_AWAY_STATUS, "1")]


def writes_to_cancel_holiday() -> list[tuple[int, str]]:
    return [(C_AWAY_STATUS, "0"), (C_AWAY_DATE, "[0,0]")]


def write_for_option(option: str, enabled: bool) -> tuple[int, str]:
    return (OPTION_CAPS[option], "1" if enabled else "0")
