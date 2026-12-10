"""Coordinateur : interroge le backend, applique le mode vacances, persiste ce qui doit l'être."""

from __future__ import annotations

import logging
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .backend import AuthError, BackendError, RadiatorBackend, TransientError
from .const import DOMAIN, UPDATE_INTERVAL
from .holiday import HolidayManager
from .models import RadiatorState

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


class CozyboxCoordinator(DataUpdateCoordinator[dict[str, RadiatorState]]):
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        backend: RadiatorBackend,
        holiday: HolidayManager,
        store: Store[dict[str, Any]],
    ) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self.backend = backend
        self.holiday = holiday
        self._store = store
        self._saved: dict[str, Any] | None = None

    async def _async_update_data(self) -> dict[str, RadiatorState]:
        try:
            states = dict(await self.backend.async_update())
            # Le mode vacances est (ré)appliqué ici : fin à la date de retour, absence réécrite si elle a disparu.
            failures = await self.holiday.async_enforce(dt_util.now(), states)
            for rid, err in failures.items():
                _LOGGER.warning("Vacances : %s n'a pas pu être mis à jour (%s)", rid, err)
            if self.holiday.changed:  # des commandes ont été envoyées : on relit l'état
                states = dict(await self.backend.async_update())
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TransientError as err:
            raise UpdateFailed(str(err), retry_after=err.retry_after) from err
        except BackendError as err:
            raise UpdateFailed(str(err)) from err
        await self.async_save()
        return states

    async def async_save(self) -> None:
        """Persiste le mode vacances, seulement s'il a changé."""
        data = {"holiday": self.holiday.to_dict()}
        if data != self._saved:
            await self._store.async_save(data)
            self._saved = data

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if data:
            self.holiday.load(data.get("holiday", {}))
            self._saved = data

    async def async_command(self, call: Awaitable[T]) -> T:
        """Exécute une commande : erreurs normalisées -> erreurs HA, puis rafraîchit l'état."""
        try:
            result = await call
        except AuthError as err:
            raise HomeAssistantError(f"Identifiants refusés : {err}") from err
        except BackendError as err:
            raise HomeAssistantError(str(err)) from err
        await self.async_save()
        await self.async_request_refresh()
        return result
