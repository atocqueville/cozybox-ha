"""Interface commune des backends et erreurs normalisées.

Un backend parle à un cloud et rend des `Radiator` / `RadiatorState`. La couche
Home Assistant (coordinator, entités) ne dépend que de ce module et de `models`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol

from .models import PilotMode, Radiator, RadiatorState, WeekSchedule


class BackendError(Exception):
    """Erreur générique d'un backend."""


class AuthError(BackendError):
    """L'authentification est vraiment refusée : l'utilisateur doit ressaisir ses identifiants.

    À ne lever que pour un refus avéré, jamais pour une panne passagère.
    """


class TransientError(BackendError):
    """Panne passagère (réseau, serveur, limite de débit...) : on réessaie plus tard."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class CommandError(BackendError):
    """Une commande a été refusée ou a échoué."""


class UnsupportedError(CommandError):
    """Le radiateur ne déclare pas la capacité demandée."""


class RadiatorBackend(Protocol):
    """Ce que la couche Home Assistant attend d'un backend."""

    @property
    def radiators(self) -> Mapping[str, Radiator]:
        """Radiateurs découverts, par identifiant stable."""
        ...

    async def async_start(self) -> None:
        """Connexion et découverte. Lève AuthError, TransientError ou BackendError."""

    async def async_stop(self) -> None:
        """Ferme la connexion."""

    async def async_update(self) -> Mapping[str, RadiatorState]:
        """Relit l'état et le rend pour tous les radiateurs."""

    async def async_set_target_temperature(self, radiator_id: str, temperature: float) -> None: ...

    async def async_set_pilot_mode(self, radiator_id: str, mode: PilotMode) -> None: ...

    async def async_set_schedule(self, radiator_id: str, schedule: WeekSchedule) -> None: ...

    async def async_set_level_temperature(self, radiator_id: str, level: str, temperature: float) -> None:
        """Température d'un niveau du programme (`ProgramSpec.levels` éditables)."""

    async def async_start_holiday(self, radiator_id: str, until: datetime) -> None:
        """Absence gérée par le radiateur jusqu'à `until` (capacité NATIVE_HOLIDAY) : il reprend seul son programme."""

    async def async_cancel_holiday(self, radiator_id: str) -> None:
        """Termine l'absence gérée par le radiateur (capacité NATIVE_HOLIDAY)."""

    async def async_set_option(self, radiator_id: str, option: str, enabled: bool) -> None:
        """Bascule un réglage exposé dans `RadiatorState.options` (capacité OPTIONS)."""
