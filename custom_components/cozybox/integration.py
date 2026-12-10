"""Mise en place de l'intégration : backend, coordinateur, plateformes, services."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import voluptuous as vol
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .backend import AuthError, BackendError, TransientError
from .backends.magellan import MagellanBackend
from .const import (
    ATTR_UNTIL,
    DOMAIN,
    SERVICE_START_HOLIDAY,
    SERVICE_STOP_HOLIDAY,
    STORAGE_VERSION,
)
from .coordinator import CozyboxCoordinator
from .holiday import HolidayManager

_LOGGER = logging.getLogger(__name__)
FRONTEND_URL = f"/{DOMAIN}_static"
FRONTEND_CARDS = ("cozybox-schedule-card.js", "cozybox-holiday-card.js", "cozybox-room-card.js")
PLATFORMS = [Platform.CLIMATE, Platform.NUMBER, Platform.SWITCH, Platform.SELECT, Platform.BINARY_SENSOR]

START_HOLIDAY_SCHEMA = vol.Schema({vol.Required(ATTR_UNTIL): cv.datetime})


@dataclass
class CozyboxData:
    coordinator: CozyboxCoordinator
    holiday: HolidayManager


type CozyboxConfigEntry = ConfigEntry[CozyboxData]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Services du domaine (vacances pour toute la maison)."""

    def loaded() -> list[CozyboxConfigEntry]:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Cozybox n'est pas configurée.")
        return entries

    async def start_holiday(call: ServiceCall) -> None:
        until = call.data[ATTR_UNTIL]
        if until.tzinfo is None:
            until = dt_util.as_local(until)
        if until <= dt_util.now():
            raise ServiceValidationError("La date de retour doit être dans le futur.")
        for entry in loaded():
            data = entry.runtime_data
            failures = await data.coordinator.async_command(data.holiday.async_start(until))
            if failures:
                _LOGGER.warning("Vacances : radiateurs en échec, nouvel essai automatique : %s", sorted(failures))

    async def stop_holiday(call: ServiceCall) -> None:
        for entry in loaded():
            data = entry.runtime_data
            await data.coordinator.async_command(data.holiday.async_stop())

    # Cartes Lovelace fournies par l'intégration : aucune ressource à ajouter à la main.
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL, str(Path(__file__).parent / "frontend"), cache_headers=False)]
    )
    # La version de l'intégration (manifest.json) sert de numéro de cache : chaque release invalide celui des navigateurs.
    version = (await async_get_integration(hass, DOMAIN)).version
    for card in FRONTEND_CARDS:
        add_extra_js_url(hass, f"{FRONTEND_URL}/{card}?v={version}")

    hass.services.async_register(DOMAIN, SERVICE_START_HOLIDAY, start_holiday, schema=START_HOLIDAY_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_STOP_HOLIDAY, stop_holiday)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry) -> bool:
    session = async_create_clientsession(hass)
    username, password = entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    # now=dt_util.now : le programme du radiateur est en heure locale.
    backend = MagellanBackend(username, password, session=session, now=dt_util.now)
    try:
        await backend.async_start()
    except AuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except TransientError as err:
        raise ConfigEntryNotReady(str(err)) from err
    except BackendError as err:
        raise ConfigEntryNotReady(str(err)) from err

    holiday = HolidayManager(backend)
    coordinator = CozyboxCoordinator(
        hass, entry, backend, holiday, Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    )
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = CozyboxData(coordinator, holiday)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CozyboxConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.coordinator.backend.async_stop()
    return unloaded
