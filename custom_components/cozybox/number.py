"""Température de chaque niveau du programme (présence jour, absence, présence nuit)."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import CozyboxRadiatorEntity
from .integration import CozyboxConfigEntry
from .models import Capability

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        LevelTemperature(coordinator, radiator, level.key, level.label)
        for radiator in coordinator.backend.radiators.values()
        if Capability.LEVEL_TEMPERATURES in radiator.capabilities and radiator.program
        for level in radiator.program.levels
        if level.temperature_editable
    )


class LevelTemperature(CozyboxRadiatorEntity, NumberEntity):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, radiator, level: str, label: str) -> None:
        super().__init__(coordinator, radiator)
        self._level = level
        self._attr_name = f"Température {label.lower()}"
        self._attr_unique_id = f"{radiator.id}_level_{level}"
        self._attr_extra_state_attributes = {"level": level}

    @property
    def native_min_value(self) -> float:
        state = self.radiator_state
        return state.min_temperature if state and state.min_temperature else 7.0

    @property
    def native_max_value(self) -> float:
        state = self.radiator_state
        return state.max_temperature if state and state.max_temperature else 28.0

    @property
    def native_value(self) -> float | None:
        state = self.radiator_state
        return state.level_temperatures.get(self._level) if state else None

    async def async_set_native_value(self, value: float) -> None:
        self.ensure_no_holiday()
        await self.coordinator.async_command(
            self.coordinator.backend.async_set_level_temperature(self._radiator.id, self._level, float(value))
        )
