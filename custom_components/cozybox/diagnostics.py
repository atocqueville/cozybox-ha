"""Diagnostics : état des radiateurs, mode vacances et journal des échecs, sans identifiants."""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .integration import CozyboxConfigEntry

TO_REDACT = {CONF_USERNAME, CONF_PASSWORD}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: CozyboxConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data.coordinator
    backend = coordinator.backend
    return async_redact_data(
        {
            "entry": dict(entry.data),
            "radiators": {rid: dataclasses.asdict(r) | {"capabilities": sorted(c.value for c in r.capabilities)}
                          for rid, r in backend.radiators.items()},
            "states": {rid: dataclasses.asdict(s) for rid, s in (coordinator.data or {}).items()},
            "holiday": coordinator.holiday.to_dict(),
            "failure_log": [
                dataclasses.asdict(f) | {"at": f.at.isoformat()} for f in backend.failure_log
            ],
        },
        TO_REDACT,
    )
