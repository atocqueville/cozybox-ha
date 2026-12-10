"""Configuration par l'interface : identifiants Cozytouch, ré-authentification."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .backend import AuthError, BackendError
from .backends.magellan import MagellanBackend
from .const import DOMAIN


class CozyboxConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _check(self, username: str, password: str) -> str | None:
        """Code d'erreur, ou None si la connexion marche."""
        backend = MagellanBackend(username, password, session=async_create_clientsession(self.hass))
        try:
            await backend.async_start()
        except AuthError:
            return "invalid_auth"
        except BackendError:
            return "cannot_connect"
        finally:
            await backend.async_stop()
        if not backend.radiators:
            return "no_radiator"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            error = await self._check(username, user_input[CONF_PASSWORD])
            if error is None:
                return self.async_create_entry(
                    title=username, data={**user_input, CONF_USERNAME: username}
                )
            errors["base"] = error
        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=(user_input or {}).get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._check(entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )
