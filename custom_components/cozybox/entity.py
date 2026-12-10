"""Base commune des entités : un appareil HA par radiateur."""

from __future__ import annotations

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CozyboxCoordinator
from .models import Radiator, RadiatorState


class CozyboxRadiatorEntity(CoordinatorEntity[CozyboxCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: CozyboxCoordinator, radiator: Radiator) -> None:
        super().__init__(coordinator)
        self._radiator = radiator
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, radiator.id)},
            name=radiator.name,
            manufacturer=radiator.manufacturer,
            model=radiator.model,
            sw_version=radiator.firmware,
        )

    @property
    def radiator_state(self) -> RadiatorState | None:
        return self.coordinator.data.get(self._radiator.id) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        state = self.radiator_state
        return super().available and state is not None and state.available

    def ensure_no_holiday(self) -> None:
        """Le mode vacances prend le pas sur tout : pas de changement de mode ni de consigne pendant l'absence."""
        if self.coordinator.holiday.active:
            raise ServiceValidationError("Mode vacances actif : quittez-le avant de changer le mode ou la consigne.")
