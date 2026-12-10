"""Intégration Home Assistant pour les radiateurs Atlantic Divali via l'API de l'application Cozytouch.

Les imports de Home Assistant sont faits dans `integration.py` : ce paquet reste importable sans HA,
ce qui permet de tester le modèle et les backends avec un simple `pytest`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .integration import CozyboxConfigEntry


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    from .integration import async_setup as setup

    return await setup(hass, config)


async def async_setup_entry(hass: HomeAssistant, entry: CozyboxConfigEntry) -> bool:
    from .integration import async_setup_entry as setup_entry

    return await setup_entry(hass, entry)


async def async_unload_entry(hass: HomeAssistant, entry: CozyboxConfigEntry) -> bool:
    from .integration import async_unload_entry as unload_entry

    return await unload_entry(hass, entry)
