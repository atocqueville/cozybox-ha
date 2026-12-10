"""Réglages à bascule exposés par le radiateur (réaction à la présence, fenêtre ouverte...)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import CozyboxRadiatorEntity
from .integration import CozyboxConfigEntry
from .models import Capability

PARALLEL_UPDATES = 1

OPTION_NAMES = {
    "occupancy_reaction": "Réaction à la présence",
    "open_window_detection": "Détection de fenêtre ouverte",
    "schedule_learning": "Planning adaptatif",
    "heating_anticipation": "Anticipation de chauffe",
}


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        RadiatorOption(coordinator, radiator, option)
        for radiator in coordinator.backend.radiators.values()
        if Capability.OPTIONS in radiator.capabilities
        for option in OPTION_NAMES
    )


class RadiatorOption(CozyboxRadiatorEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, radiator, option: str) -> None:
        super().__init__(coordinator, radiator)
        self._option = option
        self._attr_name = OPTION_NAMES[option]
        self._attr_unique_id = f"{radiator.id}_option_{option}"

    @property
    def available(self) -> bool:
        state = self.radiator_state
        return super().available and state is not None and self._option in state.options

    @property
    def is_on(self) -> bool | None:
        state = self.radiator_state
        return state.options.get(self._option) if state else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        await self.coordinator.async_command(
            self.coordinator.backend.async_set_option(self._radiator.id, self._option, enabled)
        )
