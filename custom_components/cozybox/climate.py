"""Entité `climate` d'un radiateur.

- Arrêt  -> OFF ; Manuel -> HEAT ; Programme (et Auto / externe) -> AUTO.
- Température souhaitée : en manuel c'est la consigne ; en programme c'est celle de la plage en cours (lecture
  seule). Le radiateur garde seul la décision de chauffer ou non.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ATTR_SCHEDULE, SERVICE_SET_SCHEDULE
from .entity import CozyboxRadiatorEntity
from .integration import CozyboxConfigEntry
from .models import DAYS, SCHEDULED_MODES, PilotMode, TimeSlot, WeekSchedule

PARALLEL_UPDATES = 1

_TIME = vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$", msg="format HH:MM attendu")
_SLOT = vol.Schema({vol.Required("start"): _TIME, vol.Required("end"): _TIME, vol.Optional("level"): str})
SET_SCHEDULE_SCHEMA = {
    vol.Required(ATTR_SCHEDULE): vol.Schema({vol.In(DAYS): [_SLOT]}),
}


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(CozyboxClimate(coordinator, r) for r in coordinator.backend.radiators.values())
    entity_platform.async_get_current_platform().async_register_entity_service(
        SERVICE_SET_SCHEDULE, SET_SCHEDULE_SCHEMA, "async_set_schedule"
    )


class CozyboxClimate(CozyboxRadiatorEntity, ClimateEntity):
    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.AUTO]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = 0.5

    def __init__(self, coordinator, radiator) -> None:
        super().__init__(coordinator, radiator)
        self._attr_unique_id = f"{radiator.id}_climate"

    @property
    def hvac_mode(self) -> HVACMode | None:
        state = self.radiator_state
        if state is None or state.pilot_mode is None:
            return None
        if state.pilot_mode is PilotMode.OFF:
            return HVACMode.OFF
        return HVACMode.AUTO if state.pilot_mode in SCHEDULED_MODES else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        state = self.radiator_state
        if state is None or state.heating is None:
            return None
        if state.pilot_mode is PilotMode.OFF:
            return HVACAction.OFF
        return HVACAction.HEATING if state.heating else HVACAction.IDLE

    @property
    def native_current_temperature(self) -> float | None:
        state = self.radiator_state
        return state.current_temperature if state else None

    @property
    def native_target_temperature(self) -> float | None:
        state = self.radiator_state
        return state.target_temperature if state else None

    @property
    def native_min_temp(self) -> float:
        state = self.radiator_state
        return state.min_temperature if state and state.min_temperature else 7.0

    @property
    def native_max_temp(self) -> float:
        state = self.radiator_state
        return state.max_temperature if state and state.max_temperature else 28.0

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        state = self.radiator_state
        if state is None:
            return None
        attrs: dict[str, Any] = {
            "pilot_mode": state.pilot_mode.value if state.pilot_mode else None,
            "holiday": self.coordinator.holiday.active,
        }
        if self.coordinator.holiday.until:
            attrs["holiday_until"] = self.coordinator.holiday.until.isoformat()
        if state.schedule:
            attrs["schedule"] = {
                day: [{"start": s.start, "end": s.end, "level": s.level} for s in slots]
                for day, slots in state.schedule.days.items()
            }
            attrs["program_spec"] = self._radiator.program.to_dict()
        attrs["level_temperatures"] = dict(state.level_temperatures)
        if "occupancy_reaction" in state.options:
            attrs["occupancy_reaction"] = state.options["occupancy_reaction"]
        attrs["options"] = dict(state.options)
        return attrs

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self.ensure_no_holiday()
        mode = {HVACMode.OFF: PilotMode.OFF, HVACMode.HEAT: PilotMode.MANUAL, HVACMode.AUTO: PilotMode.PROGRAM}[hvac_mode]
        await self.coordinator.async_command(self.coordinator.backend.async_set_pilot_mode(self._radiator.id, mode))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        self.ensure_no_holiday()
        state = self.radiator_state
        if state is None or state.pilot_mode is not PilotMode.MANUAL:
            # Hors manuel, le radiateur suit son programme : la « consigne » affichée est celle de la plage en cours.
            raise ServiceValidationError("La consigne ne se règle qu'en mode manuel ; en programme, le radiateur suit ses plages.")
        await self.coordinator.async_command(
            self.coordinator.backend.async_set_target_temperature(self._radiator.id, float(temperature))
        )

    async def async_set_schedule(self, schedule: dict[str, list[dict[str, str]]]) -> None:
        """Remplace les jours fournis ; les autres jours gardent leur programme."""
        state = self.radiator_state
        if state is None or state.schedule is None:
            raise ServiceValidationError("Programme illisible : modification impossible.")
        spec = self._radiator.program
        default_level = spec.levels[0].key
        days = dict(state.schedule.days)
        for day, slots in schedule.items():
            days[day] = tuple(TimeSlot(s["start"], s["end"], s.get("level", default_level)) for s in slots)
        new = WeekSchedule(days)
        try:
            new.validate(spec)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        await self.coordinator.async_command(self.coordinator.backend.async_set_schedule(self._radiator.id, new))
