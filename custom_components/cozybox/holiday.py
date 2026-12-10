"""Mode vacances : absence gérée par le radiateur jusqu'à une date, puis retour au programme.

On écrit l'absence dans chaque radiateur avec sa date de fin (capacité NATIVE_HOLIDAY) et c'est le radiateur
qui reprend seul son programme, même si Home Assistant est arrêté. `async_enforce` la réécrit seulement si elle
a disparu avant l'échéance ; l'arrêt anticipé l'annule.

Le mode vacances prend le pas sur tout : à l'activation chaque radiateur est ramené en mode programme.
Au retour, on revient TOUJOURS au programme : le mode d'avant (manuel, arrêt) n'est volontairement pas restauré.

Ce module ne dépend pas de Home Assistant : la couche HA appelle `async_enforce` à chaque mise à jour,
programme `until` avec un minuteur, et persiste `to_dict()` pour survivre à un redémarrage.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from .backend import BackendError, RadiatorBackend
from .models import Capability, PilotMode, RadiatorState


class HolidayManager:
    def __init__(self, backend: RadiatorBackend) -> None:
        self._backend = backend
        self.until: datetime | None = None
        self.ending = False  # fin demandée, restauration pas encore réussie partout
        self._pending: set[str] = set()  # radiateurs dont l'absence doit encore être terminée
        self.changed = False  # le dernier appel a envoyé au moins une commande (l'état lu est alors périmé)

    @property
    def active(self) -> bool:
        return self.until is not None or self.ending

    def is_due(self, now: datetime) -> bool:
        return self.until is not None and now >= self.until

    def _targets(self) -> list[str]:
        return [
            rid for rid, radiator in self._backend.radiators.items()
            if Capability.SET_PILOT_MODE in radiator.capabilities and Capability.NATIVE_HOLIDAY in radiator.capabilities
        ]

    async def async_start(self, until: datetime) -> dict[str, BackendError]:
        """Active les vacances jusqu'à `until`. Rend les échecs par radiateur ; `async_enforce` réessaiera."""
        if until.tzinfo is None:
            raise ValueError("`until` doit avoir un fuseau horaire.")
        self.changed = False
        states = await self._backend.async_update()
        self.until, self.ending = until, False
        self._pending.update(self._targets())
        return await self._apply(states)

    async def async_enforce(
        self, now: datetime, states: Mapping[str, RadiatorState] | None = None
    ) -> dict[str, BackendError]:
        """À appeler à chaque mise à jour : termine à la date, réécrit l'absence si elle a disparu, finit une restauration.

        `states` : l'état que l'appelant vient de lire (évite une relecture). `changed` dit si des commandes ont suivi.
        """
        self.changed = False
        if not self.active:
            return {}
        if self.ending or self.is_due(now):
            return await self.async_stop(states)
        return await self._apply(states if states is not None else await self._backend.async_update())

    async def async_stop(self, states: Mapping[str, RadiatorState] | None = None) -> dict[str, BackendError]:
        """Fin des vacances : l'absence est annulée et le programme reprend. Réessayable."""
        self.until, self.ending = None, True
        failures: dict[str, BackendError] = {}
        if states is None and self._pending:
            states = await self._backend.async_update()
        for rid in list(self._pending):
            try:
                if rid not in self._backend.radiators:
                    self._pending.discard(rid)
                    continue
                state = states.get(rid) if states is not None else None
                if state is not None and state.holiday_until is not None:  # sinon le radiateur a déjà fini seul
                    self.changed = True
                    await self._backend.async_cancel_holiday(rid)
                if state and state.pilot_mode is not PilotMode.PROGRAM:
                    self.changed = True
                    await self._backend.async_set_pilot_mode(rid, PilotMode.PROGRAM)
            except BackendError as exc:
                failures[rid] = exc
            else:
                self._pending.discard(rid)
        self.ending = bool(self._pending)
        return failures

    async def _apply(self, states: Mapping[str, RadiatorState]) -> dict[str, BackendError]:
        failures: dict[str, BackendError] = {}
        for rid in self._targets():
            state = states.get(rid)
            if state is None or not state.available:
                failures[rid] = BackendError("radiateur indisponible")
                continue
            try:
                if state.pilot_mode is not PilotMode.PROGRAM:
                    self.changed = True
                    await self._backend.async_set_pilot_mode(rid, PilotMode.PROGRAM)
                if state.holiday_until is None and self.until is not None:
                    self.changed = True
                    await self._backend.async_start_holiday(rid, self.until)
            except BackendError as exc:
                failures[rid] = exc
        return failures

    # --- persistance (la couche HA stocke ce dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "until": self.until.isoformat() if self.until else None,
            "ending": self.ending,
            "pending": sorted(self._pending),
        }

    def load(self, data: dict[str, Any]) -> None:
        self.until = datetime.fromisoformat(data["until"]) if data.get("until") else None
        self.ending = bool(data.get("ending"))
        self._pending = set(data.get("pending", []))
