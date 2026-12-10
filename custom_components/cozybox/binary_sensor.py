"""Mode vacances de la maison : actif ou non, et date de retour."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CozyboxCoordinator
from .integration import CozyboxConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([HolidaySensor(entry.runtime_data.coordinator, entry.entry_id)])


class HolidaySensor(CoordinatorEntity[CozyboxCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "holiday"

    def __init__(self, coordinator: CozyboxCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_holiday"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)}, name="Maison", manufacturer="Atlantic")

    @property
    def is_on(self) -> bool:
        return self.coordinator.holiday.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self.coordinator.holiday.until
        return {"until": until.isoformat() if until else None, "ending": self.coordinator.holiday.ending}
