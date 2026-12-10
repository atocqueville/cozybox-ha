"""Backend magellan avec un faux transport HTTP : authentification, lecture, écritures, erreurs."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from custom_components.cozybox.backend import AuthError, CommandError, TransientError, UnsupportedError
from custom_components.cozybox.backends import magellan_mapping as m
from custom_components.cozybox.backends.magellan import MagellanBackend
from custom_components.cozybox.models import PilotMode

NOW = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)
SETUP = json.loads((Path(__file__).parent / "fixtures" / "magellan_setup.json").read_text())


def run(coro):
    return asyncio.run(coro)


class FakeApi:
    def __init__(self):
        self.calls = []
        self.token_status = 200
        self.token_body = {"access_token": "tok", "expires_in": 3600}
        self.write_status = 201
        self.exec_states = [3]
        self.setup = json.loads(json.dumps(SETUP))

    async def __call__(self, method, url, *, headers=None, data=None, json=None):
        path = url.split("groupe-atlantic.com", 1)[1]
        self.calls.append((method, path, data, json))
        if path == "/users/token":
            return self.token_status, self.token_body, {}
        if path == "/magellan/cozytouch/setupviewv2":
            return 200, self.setup, {}
        if path == "/magellan/executions/writecapability":
            return self.write_status, 555, {}
        if path == "/magellan/executions/555":
            return 200, {"state": self.exec_states.pop(0) if len(self.exec_states) > 1 else self.exec_states[0]}, {}
        raise AssertionError(path)

    def writes(self):
        return [(j["capabilityId"], j["value"]) for _, p, _, j in self.calls if p.endswith("writecapability")]


async def _sleep(_):
    return None


def make(api=None):
    api = api or FakeApi()
    backend = MagellanBackend("a@b.c", "pw", transport=api, now=lambda: NOW, sleep=_sleep)
    run(backend.async_start())
    return backend, api


def rid(backend):
    return next(iter(backend.radiators))


def test_discovery_login_and_state():
    backend, api = make()
    assert len(backend.radiators) == 1
    login = next(c for c in api.calls if c[1] == "/users/token")
    assert login[2]["username"] == "GA-PRIVATEPERSON/a@b.c" and login[2]["grant_type"] == "password"
    state = run(backend.async_update())[rid(backend)]
    assert state.pilot_mode is PilotMode.PROGRAM and state.available
    assert sum(1 for c in api.calls if c[1] == "/users/token") == 1  # un seul jeton réutilisé


def test_manual_mode_then_target():
    backend, api = make()
    r = rid(backend)
    run(backend.async_set_pilot_mode(r, PilotMode.MANUAL))
    assert api.writes() == [(184, "0")]
    run(backend.async_set_target_temperature(r, 20))
    assert api.writes()[-1] == (40, "20.0")


def test_target_refused_in_program_mode_and_out_of_bounds():
    backend, api = make()
    with pytest.raises(CommandError, match="manuel"):
        run(backend.async_set_target_temperature(rid(backend), 20))
    run(backend.async_set_pilot_mode(rid(backend), PilotMode.MANUAL))
    with pytest.raises(CommandError, match="hors limites"):
        run(backend.async_set_target_temperature(rid(backend), 40))
    assert api.writes() == [(184, "0")]


def test_holiday_start_and_cancel():
    backend, api = make()
    r = rid(backend)
    until = NOW + timedelta(minutes=2)
    run(backend.async_start_holiday(r, until))
    assert api.writes() == [(100260, f"[{int(NOW.timestamp())},{int(until.timestamp())}]"), (100261, "1")]
    assert run(backend.async_update())[r].holiday_until == until
    run(backend.async_cancel_holiday(r))
    assert api.writes()[-2:] == [(100261, "0"), (100260, "[0,0]")]
    assert run(backend.async_update())[r].holiday_until is None
    with pytest.raises(CommandError):
        run(backend.async_start_holiday(r, NOW - timedelta(minutes=1)))


def test_unchanged_schedule_writes_nothing():
    backend, api = make()
    state = run(backend.async_update())[rid(backend)]
    run(backend.async_set_schedule(rid(backend), state.schedule))
    assert api.writes() == []


def test_unconfirmed_write_is_a_command_error():
    api = FakeApi()
    api.exec_states = [1]
    backend, _ = make(api)
    with pytest.raises(CommandError, match="non confirmée"):
        run(backend.async_set_pilot_mode(rid(backend), PilotMode.MANUAL))


def test_refused_write():
    api = FakeApi()
    api.write_status = 400
    backend, _ = make(api)
    with pytest.raises(CommandError):
        run(backend.async_set_pilot_mode(rid(backend), PilotMode.MANUAL))


def test_invalid_grant_is_auth_error_immediately():
    api = FakeApi()
    api.token_status, api.token_body = 400, {"error": "invalid_grant"}
    backend = MagellanBackend("a@b.c", "pw", transport=api, now=lambda: NOW, sleep=_sleep)
    with pytest.raises(AuthError):
        run(backend.async_start())
    assert len(backend.failure_log) == 1


def test_ambiguous_refusals_are_retried_before_auth_error():
    api = FakeApi()
    api.token_status, api.token_body = 401, {}
    backend = MagellanBackend("a@b.c", "pw", transport=api, now=lambda: NOW, sleep=_sleep)
    for _ in range(2):
        with pytest.raises(TransientError):
            run(backend.async_start())
    with pytest.raises(AuthError):
        run(backend.async_start())


def test_rate_limit_and_unknown_option():
    api = FakeApi()
    api.token_status, api.token_body = 429, {}
    backend = MagellanBackend("a@b.c", "pw", transport=api, now=lambda: NOW, sleep=_sleep)
    with pytest.raises(TransientError) as info:
        run(backend.async_start())
    assert info.value.retry_after
    ok, _ = make()
    with pytest.raises(UnsupportedError):
        run(ok.async_set_option(rid(ok), "inconnue", True))
