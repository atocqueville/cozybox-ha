"""Traduction API de l'app (magellan) <-> modèle normalisé, sur un relevé réel d'un Divali Neo (tests/fixtures)."""

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from custom_components.cozybox.backends import magellan_mapping as m
from custom_components.cozybox.models import DAYS, Capability, PilotMode, TimeSlot, WeekSchedule

NOW = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)


def setup():
    return json.loads((Path(__file__).parent / "fixtures" / "magellan_setup.json").read_text())[0]["devices"]


def room_of(devices):
    return next(d for d in devices if m.is_room(d))


def set_cap(device, cap, value):
    for c in device["capabilities"]:
        if c["capabilityId"] == cap:
            c["value"] = value
            return
    device["capabilities"].append({"capabilityId": cap, "value": value})


def test_discovery_finds_the_room_and_its_radiator():
    devices = setup()
    assert [d["name"] for d in devices if m.is_room(d)] == ["ROOM_0"]
    room = room_of(devices)
    children = m.children_of(room, devices)
    assert [c["name"] for c in children] == ["THZONE_0"]
    radiator = m.describe_radiator(room, children)
    assert radiator.id == f"ga-{room['deviceId']}"
    assert radiator.name == "Bureau" and radiator.protocol == "zigbee"
    assert radiator.model == "DIVALI NEO H 750W BLC" and radiator.power_w == 750
    assert Capability.NATIVE_HOLIDAY in radiator.capabilities
    assert radiator.program is m.NEO_PROGRAM_SPEC


def test_state_in_program_mode():
    devices = setup()
    room = room_of(devices)
    state = m.build_state(room, m.children_of(room, devices), NOW)
    assert state.available and state.pilot_mode is PilotMode.PROGRAM
    assert state.target_temperature == 19.0 and state.current_temperature == 19.01  # consigne de la plage au relevé
    assert state.heating is False and state.max_temperature == 28.0
    assert state.level_temperatures == {"presence_day": 19.0, "absence": 15.5, "presence_night": 17.0}
    assert state.holiday_until is None
    assert state.options["occupancy_reaction"] is True and state.options["open_window_detection"] is False


def test_the_radiator_own_minimum_temperature_is_read():
    devices = setup()
    room = room_of(devices)
    assert m.build_state(room, [], NOW).min_temperature == 7.0
    set_cap(room, m.C_MIN_SETPOINT, "12.00000000000000000000")  # Grande Chambre : borne basse à 12 °C
    assert m.build_state(room, [], NOW).min_temperature == 12.0


def test_schedule_reading_and_the_leading_segment_of_the_day():
    devices = setup()
    schedule = m.parse_schedule(m.capabilities_of(room_of(devices)))
    assert schedule.days["monday"] == (
        TimeSlot("00:00", "07:30", "presence_night"),  # état de la fin de dimanche
        TimeSlot("07:30", "22:30", "presence_day"),
        TimeSlot("22:30", "24:00", "presence_night"),
    )
    assert [s.level for s in schedule.days["wednesday"]] == [
        "presence_night", "presence_day", "absence", "presence_day", "presence_night"]
    schedule.validate(m.NEO_PROGRAM_SPEC)


def test_writing_the_schedule_back_changes_nothing():
    caps = m.capabilities_of(room_of(setup()))
    assert m.changed_days(m.parse_schedule(caps), caps) == {}


def test_only_changed_days_are_written_and_the_neighbour_day_follows():
    caps = m.capabilities_of(room_of(setup()))
    days = dict(m.parse_schedule(caps).days)
    # dimanche finit maintenant en « jour » : le lundi doit alors démarrer à 00:00 en nuit, explicitement
    days["sunday"] = (TimeSlot("00:00", "07:30", "presence_night"), TimeSlot("07:30", "24:00", "presence_day"))
    changes = m.changed_days(WeekSchedule(days), caps)
    assert set(changes) == {m.DAY_CAPS["sunday"], m.DAY_CAPS["monday"]}
    assert json.loads(changes[m.DAY_CAPS["sunday"]])[:2] == [[450, 1], [0, 0]]  # début de nuit = fin de samedi : implicite
    assert json.loads(changes[m.DAY_CAPS["monday"]])[0] == [0, 3]


def test_invalid_schedule_is_refused_before_any_write():
    caps = m.capabilities_of(room_of(setup()))
    days = dict(m.parse_schedule(caps).days)
    days["monday"] = (TimeSlot("00:00", "07:10", "presence_night"), TimeSlot("07:10", "24:00", "presence_day"))
    with pytest.raises(ValueError, match="15 minutes"):
        m.changed_days(WeekSchedule(days), caps)


def test_holiday_window_and_displayed_target():
    devices = setup()
    room = room_of(devices)
    end = NOW + timedelta(minutes=10)
    set_cap(room, m.C_AWAY_DATE, f"[{int(NOW.timestamp())},{int(end.timestamp())}]")
    set_cap(room, m.C_AWAY_STATUS, "1")
    set_cap(room, m.C_AWAY_HEATING, "7")
    state = m.build_state(room, [], NOW)
    assert state.holiday_until == end and state.target_temperature == 7.0
    assert m.build_state(room, [], NOW + timedelta(minutes=11)).holiday_until is None  # expirée, pas encore remise à 0
    set_cap(room, m.C_AWAY_STATUS, "2")  # planifiée : seulement une fois commencée
    assert m.build_state(room, [], NOW - timedelta(minutes=5)).holiday_until is None
    assert m.build_state(room, [], NOW + timedelta(minutes=1)).holiday_until == end


@pytest.mark.parametrize(("op", "mode", "expected"), [
    ("4", "0", PilotMode.MANUAL), ("4", "1", PilotMode.PROGRAM), ("4", "2", PilotMode.AUTO), ("0", "1", PilotMode.OFF),
])
def test_pilot_mode_reading(op, mode, expected):
    room = copy.deepcopy(room_of(setup()))
    set_cap(room, m.C_OP_MODE, op)
    set_cap(room, m.C_SETPOINT_MODE, mode)
    assert m.build_state(room, [], NOW).pilot_mode is expected


def test_unavailable_when_the_room_or_its_radiator_is_unreachable():
    devices = setup()
    room = room_of(devices)
    children = m.children_of(room, devices)
    children[0] = {**children[0], "isAvailable": False, "isAvailableTimestamp": 1796855168}
    assert m.build_state(room, children, NOW).available is False


def test_a_never_reported_availability_flag_does_not_make_the_radiator_unavailable():
    devices = setup()
    room = {**room_of(devices), "isAvailable": False, "isAvailableTimestamp": 0}
    children = [{**c, "isAvailable": False, "isAvailableTimestamp": 0} for c in m.children_of(room, devices)]
    assert m.build_state(room, children, NOW).available is True


def test_command_builders_use_the_validated_writes():
    assert m.writes_for_pilot_mode(PilotMode.MANUAL, leaving_off=False) == [(184, "0")]
    assert m.writes_for_pilot_mode(PilotMode.PROGRAM, leaving_off=True) == [(7, "4"), (184, "1")]
    assert m.writes_for_pilot_mode(PilotMode.OFF, leaving_off=False) == [(7, "0")]
    assert m.write_for_target(20) == (40, "20.0")
    assert m.writes_to_cancel_holiday() == [(100261, "0"), (100260, "[0,0]")]
    start, end = NOW, NOW + timedelta(minutes=2)
    assert m.writes_for_holiday(start, end) == [(100260, f"[{int(start.timestamp())},{int(end.timestamp())}]"), (100261, "1")]
    assert m.write_for_level_temperature("absence", 15.0, "[15.5,0]") == (100196, "[15.0,0]")
    assert m.write_for_option("occupancy_reaction", False) == (100103, "0")
