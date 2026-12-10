"""Mode vacances : absence native jusqu'à une date, prise de priorité, restauration."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from custom_components.cozybox.backend import CommandError
from custom_components.cozybox.holiday import HolidayManager
from custom_components.cozybox.models import Capability, PilotMode, Radiator, RadiatorState

CAPS = frozenset({Capability.SET_PILOT_MODE, Capability.SET_TARGET_TEMPERATURE, Capability.NATIVE_HOLIDAY})
NOW = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
UNTIL = NOW + timedelta(days=7)


def run(coro):
    return asyncio.run(coro)


class FakeBackend:
    """Applique les commandes à l'état comme le vrai radiateur (mode, absence avec date de fin)."""

    def __init__(self, modes: dict[str, PilotMode]) -> None:
        self.radiators = {rid: Radiator(rid, rid, "zigbee", capabilities=CAPS) for rid in modes}
        self.mode, self.holiday = dict(modes), {}
        self.calls: list[tuple] = []
        self.fail: set[str] = set()
        self.updates = 0

    async def async_update(self):
        self.updates += 1
        return {
            rid: RadiatorState(available=True, pilot_mode=self.mode[rid], holiday_until=self.holiday.get(rid))
            for rid in self.radiators
        }

    def _check(self, rid, *call):
        if rid in self.fail:
            raise CommandError("boom")
        self.calls.append((rid, *call))

    async def async_set_pilot_mode(self, rid, mode):
        self._check(rid, "mode", mode)
        self.mode[rid] = mode

    async def async_start_holiday(self, rid, until):
        self._check(rid, "start", until)
        self.holiday[rid] = until

    async def async_cancel_holiday(self, rid):
        self._check(rid, "cancel")
        self.holiday.pop(rid, None)


def test_start_writes_the_absence_on_every_radiator_whatever_their_mode():
    backend = FakeBackend({"a": PilotMode.PROGRAM, "b": PilotMode.MANUAL, "c": PilotMode.OFF})
    manager = HolidayManager(backend)
    assert run(manager.async_start(UNTIL)) == {}
    assert all(backend.mode[r] is PilotMode.PROGRAM for r in "abc")
    assert all(backend.holiday[r] == UNTIL for r in "abc")
    assert manager.active


def test_stop_cancels_the_absence_and_always_returns_to_the_program():
    backend = FakeBackend({"a": PilotMode.PROGRAM, "b": PilotMode.MANUAL})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    assert run(manager.async_stop()) == {}
    assert not backend.holiday and not manager.active
    assert all(m is PilotMode.PROGRAM for m in backend.mode.values())


def test_the_radiator_ends_the_absence_alone_and_is_not_rewritten_in_between():
    backend = FakeBackend({"a": PilotMode.PROGRAM})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    run(manager.async_enforce(UNTIL - timedelta(hours=1)))
    assert [c for c in backend.calls if c[1] == "start"] == [("a", "start", UNTIL)]  # pas réécrite
    backend.holiday.clear()  # le radiateur a fini seul
    run(manager.async_enforce(UNTIL + timedelta(minutes=1)))
    assert not manager.active and not any(c[1] == "cancel" for c in backend.calls)


def test_enforce_rewrites_the_absence_if_someone_cuts_it_before_the_return_date():
    backend = FakeBackend({"a": PilotMode.PROGRAM})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    backend.holiday.clear()  # coupée sur l'écran du radiateur
    backend.mode["a"] = PilotMode.MANUAL
    run(manager.async_enforce(NOW + timedelta(days=1)))
    assert backend.mode["a"] is PilotMode.PROGRAM and backend.holiday["a"] == UNTIL


def test_a_failing_radiator_does_not_block_the_others_and_is_retried():
    backend = FakeBackend({"a": PilotMode.PROGRAM, "b": PilotMode.PROGRAM})
    backend.fail.add("a")
    manager = HolidayManager(backend)
    failures = run(manager.async_start(UNTIL))
    assert failures.keys() == {"a"} and "b" in backend.holiday and "a" not in backend.holiday
    backend.fail.clear()
    run(manager.async_enforce(NOW + timedelta(days=1)))
    assert "a" in backend.holiday


def test_a_failed_restoration_is_retried_until_it_works():
    backend = FakeBackend({"a": PilotMode.PROGRAM, "b": PilotMode.MANUAL})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    backend.fail.add("b")
    assert run(manager.async_stop()).keys() == {"b"} and manager.ending
    backend.fail.clear()
    run(manager.async_enforce(NOW + timedelta(days=8)))
    assert not manager.active and not backend.holiday and backend.mode["b"] is PilotMode.PROGRAM


def test_persistence_round_trip_survives_a_restart():
    backend = FakeBackend({"a": PilotMode.MANUAL})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    restored = HolidayManager(backend)
    restored.load(manager.to_dict())
    assert restored.until == manager.until and restored.active
    run(restored.async_stop())
    assert backend.mode["a"] is PilotMode.PROGRAM and not backend.holiday


def test_enforce_reuses_the_state_it_is_given_and_reports_whether_it_wrote():
    backend = FakeBackend({"a": PilotMode.PROGRAM, "b": PilotMode.PROGRAM})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    reads = backend.updates
    states = run(backend.async_update())
    reads += 1
    run(manager.async_enforce(NOW + timedelta(days=1), states))
    assert backend.updates == reads and not manager.changed  # rien à corriger : aucune lecture ni commande en plus
    backend.holiday.clear()
    states = run(backend.async_update())
    run(manager.async_enforce(NOW + timedelta(days=1), states))
    assert manager.changed and backend.holiday["a"] == UNTIL and backend.holiday["b"] == UNTIL


def test_stop_reads_the_state_only_once_whatever_the_number_of_radiators():
    backend = FakeBackend({r: PilotMode.PROGRAM for r in "abcd"})
    manager = HolidayManager(backend)
    run(manager.async_start(UNTIL))
    reads = backend.updates
    run(manager.async_stop())
    assert backend.updates == reads + 1 and not backend.holiday
