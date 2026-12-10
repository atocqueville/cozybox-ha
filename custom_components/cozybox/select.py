"""Sélecteur du mode de pilotage : manuel, programme ou arrêt."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import CozyboxRadiatorEntity
from .integration import CozyboxConfigEntry
from .models import SCHEDULED_MODES, PilotMode

PARALLEL_UPDATES = 1
# Options exposées. « auto » et « externe » du radiateur sont regroupés sous « programme » : on ne
# propose pas de passer en pilotage externe (fil pilote), qui laisserait le radiateur sans programme.
OPTIONS = ["manual", "program", "off"]
_TO_MODE = {"manual": PilotMode.MANUAL, "program": PilotMode.PROGRAM, "off": PilotMode.OFF}


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(PilotModeSelect(coordinator, r) for r in coordinator.backend.radiators.values())


class PilotModeSelect(CozyboxRadiatorEntity, SelectEntity):
    _attr_translation_key = "pilot_mode"
    _attr_options = OPTIONS

    def __init__(self, coordinator, radiator) -> None:
        super().__init__(coordinator, radiator)
        self._attr_unique_id = f"{radiator.id}_pilot_mode"

    @property
    def current_option(self) -> str | None:
        state = self.radiator_state
        if state is None or state.pilot_mode is None:
            return None
        if state.pilot_mode in SCHEDULED_MODES:
            return "program"
        return state.pilot_mode.value

    async def async_select_option(self, option: str) -> None:
        self.ensure_no_holiday()
        await self.coordinator.async_command(
            self.coordinator.backend.async_set_pilot_mode(self._radiator.id, _TO_MODE[option])
        )
