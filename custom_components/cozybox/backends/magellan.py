"""Backend `RadiatorBackend` pour l'API de l'app Cozytouch (« magellan », apis.groupe-atlantic.com).

C'est là que vivent les radiateurs Divali rattachés à la CozyBox (Zigbee). Même compte que l'app. Pas de flux d'événements : le coordinateur interroge la liste de l'installation (setupviewv2) et
relit juste après chaque commande.

Écriture d'une capacité : POST /magellan/executions/writecapability, puis suivi de l'exécution jusqu'à
l'état 3 (terminé). Mesuré : effet visible en moins de 4 s, donc pas d'« état en attente » à afficher.

Authentification : mot de passe (pas de jeton de rafraîchissement) -> reconnexion complète à l'expiration.
Une seule connexion à la fois ; un refus avéré (`invalid_grant`) lève tout de suite AuthError, les échecs
ambigus sont réessayés avant de demander une ressaisie.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from aiohttp import ClientError, ClientSession

from ..backend import AuthError, BackendError, CommandError, TransientError, UnsupportedError
from ..const import COZYTOUCH_API, COZYTOUCH_CLIENT_ID
from ..models import Capability, PilotMode, Radiator, RadiatorState, WeekSchedule
from . import magellan_mapping as mapping

_LOGGER = logging.getLogger(__name__)



@dataclass(frozen=True, slots=True)
class FailureRecord:
    """Un échec, daté, pour les diagnostics."""

    at: datetime
    operation: str
    error_type: str
    message: str
    classified_as: str
    consecutive_suspect: int


SUSPECT_AUTH_THRESHOLD = 3
RATE_LIMIT_RETRY_SECONDS = 60.0
TOKEN_MARGIN_SECONDS = 60.0
DEFAULT_TOKEN_SECONDS = 3600.0
EXECUTION_POLLS = 8
EXECUTION_DONE = 3
USERNAME_PREFIX = "GA-PRIVATEPERSON/"

# transport(method, url, headers, data, json) -> (statut HTTP, corps décodé, en-têtes)
Transport = Callable[..., Awaitable[tuple[int, Any, Mapping[str, str]]]]


class MagellanBackend:
    def __init__(
        self,
        username: str,
        password: str,
        *,
        session: ClientSession | None = None,
        transport: Transport | None = None,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._username, self._password = username, password
        self._session = session
        self._owns_session = session is None and transport is None
        self._transport = transport or self._http
        self._now, self._clock, self._sleep = now, clock, sleep
        self._lock = asyncio.Lock()
        self._token: str | None = None
        self._token_deadline = 0.0
        self._suspect_auth_failures = 0
        self._devices: list[dict[str, Any]] = []
        self._rooms: dict[str, dict[str, Any]] = {}
        self._children: dict[str, list[dict[str, Any]]] = {}
        self._radiators: dict[str, Radiator] = {}
        self.failure_log: deque[FailureRecord] = deque(maxlen=50)

    # ----------------------------------------------------------------- interface publique

    @property
    def radiators(self) -> Mapping[str, Radiator]:
        return self._radiators

    async def async_start(self) -> None:
        async with self._lock:
            await self._guard("connexion", self._refresh)

    async def async_stop(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()

    async def async_update(self) -> Mapping[str, RadiatorState]:
        async with self._lock:
            await self._guard("mise à jour", self._refresh)
        return self._states()

    async def async_set_pilot_mode(self, radiator_id: str, mode: PilotMode) -> None:
        room = self._require(radiator_id, Capability.SET_PILOT_MODE)
        state = self._state_of(radiator_id)
        try:
            writes = mapping.writes_for_pilot_mode(mode, leaving_off=state.pilot_mode is PilotMode.OFF)
        except ValueError as err:
            raise UnsupportedError(str(err)) from err
        await self._write_all(room, writes)

    async def async_set_target_temperature(self, radiator_id: str, temperature: float) -> None:
        room = self._require(radiator_id, Capability.SET_TARGET_TEMPERATURE)
        state = self._state_of(radiator_id)
        if state.pilot_mode is not PilotMode.MANUAL:
            raise CommandError("La consigne ne se règle qu'en mode manuel ; en programme, la consigne est celle de la plage.")
        minimum = state.min_temperature or mapping.MIN_TEMPERATURE
        maximum = state.max_temperature or mapping.DEFAULT_MAX_TEMPERATURE
        if not minimum <= temperature <= maximum:
            raise CommandError(f"Consigne {temperature} hors limites ({minimum} à {maximum}).")
        await self._write_all(room, [mapping.write_for_target(temperature)])

    async def async_set_level_temperature(self, radiator_id: str, level: str, temperature: float) -> None:
        room = self._require(radiator_id, Capability.LEVEL_TEMPERATURES)
        if level not in mapping.C_LEVEL_TEMPS:
            raise UnsupportedError(f"Niveau « {level} » inconnu.")
        state = self._state_of(radiator_id)
        minimum = state.min_temperature or mapping.MIN_TEMPERATURE
        maximum = state.max_temperature or mapping.DEFAULT_MAX_TEMPERATURE
        if not minimum <= temperature <= maximum:
            raise CommandError(f"Température {temperature} hors limites ({minimum} à {maximum}).")
        current = mapping.capabilities_of(room).get(mapping.C_LEVEL_TEMPS[level])
        await self._write_all(room, [mapping.write_for_level_temperature(level, temperature, current)])

    async def async_set_schedule(self, radiator_id: str, schedule: WeekSchedule) -> None:
        room = self._require(radiator_id, Capability.SCHEDULE)
        try:
            writes = list(mapping.changed_days(schedule, mapping.capabilities_of(room)).items())
        except ValueError as err:
            raise CommandError(str(err)) from err
        await self._write_all(room, writes)

    async def async_start_holiday(self, radiator_id: str, until: datetime) -> None:
        room = self._require(radiator_id, Capability.NATIVE_HOLIDAY)
        now = self._now()
        if until <= now:
            raise CommandError("La date de retour doit être dans le futur.")
        await self._write_all(room, mapping.writes_for_holiday(now, until))

    async def async_cancel_holiday(self, radiator_id: str) -> None:
        room = self._require(radiator_id, Capability.NATIVE_HOLIDAY)
        await self._write_all(room, mapping.writes_to_cancel_holiday())

    async def async_set_option(self, radiator_id: str, option: str, enabled: bool) -> None:
        room = self._require(radiator_id, Capability.OPTIONS)
        if option not in mapping.OPTION_CAPS:
            raise UnsupportedError(f"Réglage « {option} » inconnu.")
        await self._write_all(room, [mapping.write_for_option(option, enabled)])

    # ----------------------------------------------------------------- état

    async def _refresh(self) -> None:
        status, body, _ = await self._authorized("GET", "/magellan/cozytouch/setupviewv2")
        if status != 200 or not isinstance(body, list) or not body or not isinstance(body[0], dict):
            raise TransientError(f"Lecture de l'installation impossible (HTTP {status}).")
        self._devices = body[0].get("devices", [])
        self._rooms = {mapping.radiator_id(d): d for d in self._devices if mapping.is_room(d)}
        self._children = {rid: mapping.children_of(room, self._devices) for rid, room in self._rooms.items()}
        self._radiators = {rid: mapping.describe_radiator(room, self._children[rid]) for rid, room in self._rooms.items()}

    def _states(self) -> dict[str, RadiatorState]:
        now = self._now()
        return {rid: mapping.build_state(room, self._children[rid], now) for rid, room in self._rooms.items()}

    def _state_of(self, radiator_id: str) -> RadiatorState:
        return mapping.build_state(self._rooms[radiator_id], self._children[radiator_id], self._now())

    def _require(self, radiator_id: str, capability: Capability) -> dict[str, Any]:
        radiator = self._radiators.get(radiator_id)
        if radiator is None:
            raise BackendError(f"Radiateur inconnu : {radiator_id}")
        if capability not in radiator.capabilities:
            raise UnsupportedError(f"{radiator.name} ne déclare pas la capacité {capability.value}.")
        return self._rooms[radiator_id]

    # ----------------------------------------------------------------- écriture

    async def _write_all(self, room: dict[str, Any], writes: list[tuple[int, str]]) -> None:
        """Écritures dans l'ordre. L'état local est mis à jour au fur et à mesure (relecture complète ensuite)."""
        async with self._lock:
            for capability, value in writes:
                await self._guard(
                    f"écriture {capability}", lambda c=capability, v=value: self._write(room, c, v), command=True
                )

    async def _write(self, room: dict[str, Any], capability: int, value: str) -> None:
        body = {"capabilityId": capability, "deviceId": room["deviceId"], "value": str(value)}
        _LOGGER.debug("écriture capacité %s = %s -> appareil %s", capability, value, room["deviceId"])
        status, payload, _ = await self._authorized("POST", "/magellan/executions/writecapability", json=body)
        if status != 201:
            raise CommandError(f"Écriture refusée (HTTP {status}) : {payload}")
        execution = payload if isinstance(payload, (str, int)) else (payload or {}).get("id") or (payload or {}).get("executionId")
        if execution is None:
            raise CommandError(f"Réponse d'écriture inattendue : {payload}")
        state = None
        for _ in range(EXECUTION_POLLS):
            await self._sleep(1)
            status, result, _ = await self._authorized("GET", f"/magellan/executions/{execution}")
            state = result.get("state") if isinstance(result, dict) else result
            if status == 200 and state == EXECUTION_DONE:
                self._apply_local(room, capability, str(value))
                return
        raise CommandError(f"Écriture non confirmée après {EXECUTION_POLLS} s (état {state}).")

    @staticmethod
    def _apply_local(room: dict[str, Any], capability: int, value: str) -> None:
        for entry in room.get("capabilities", []):
            if int(entry["capabilityId"]) == capability:
                entry["value"] = value
                return
        room.setdefault("capabilities", []).append({"capabilityId": capability, "value": value})

    # ----------------------------------------------------------------- HTTP et authentification

    async def _http(self, method: str, url: str, *, headers=None, data=None, json=None) -> tuple[int, Any, Mapping[str, str]]:
        if self._session is None:
            self._session = ClientSession(timeout=__import__("aiohttp").ClientTimeout(total=30))
        async with self._session.request(method, url, headers=headers, data=data, json=json) as response:
            try:
                body = await response.json(content_type=None)
            except ValueError:
                body = await response.text()
            return response.status, body, dict(response.headers)

    async def _authorized(self, method: str, path: str, *, json: Any = None) -> tuple[int, Any, Mapping[str, str]]:
        """Requête avec jeton ; une reconnexion si le serveur le refuse (jeton expiré)."""
        for attempt in range(2):
            await self._ensure_token()
            status, body, headers = await self._transport(
                method, f"{COZYTOUCH_API}{path}",
                headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}, data=None, json=json,
            )
            if status == 401 and attempt == 0:
                self._token = None
                continue
            if status == 429:
                raise TransientError("Limite de débit atteinte.", retry_after=_retry_after(headers))
            if status >= 500:
                raise TransientError(f"Serveur Atlantic indisponible (HTTP {status}).")
            return status, body, headers
        raise AuthError("Le serveur refuse le jeton après reconnexion.")

    async def _ensure_token(self) -> None:
        if self._token is not None and self._clock() < self._token_deadline:
            return
        status, body, headers = await self._transport(
            "POST", f"{COZYTOUCH_API}/users/token",
            headers={"Authorization": f"Basic {COZYTOUCH_CLIENT_ID}"},
            data={"grant_type": "password", "scope": "openid", "username": f"{USERNAME_PREFIX}{self._username}", "password": self._password},
            json=None,
        )
        error = body.get("error") if isinstance(body, dict) else None
        if status == 200 and isinstance(body, dict) and body.get("access_token"):
            self._token = str(body["access_token"])
            self._token_deadline = self._clock() + float(body.get("expires_in") or DEFAULT_TOKEN_SECONDS) - TOKEN_MARGIN_SECONDS
            self._suspect_auth_failures = 0
            return
        self._token = None
        if error == "invalid_grant":
            raise AuthError("Identifiants refusés par Atlantic (invalid_grant).")
        if status == 429:
            raise TransientError("Limite de débit à la connexion.", retry_after=_retry_after(headers))
        if status in (400, 401, 403):
            self._suspect_auth_failures += 1
            if self._suspect_auth_failures >= SUSPECT_AUTH_THRESHOLD:
                raise AuthError(f"Connexion refusée {self._suspect_auth_failures} fois de suite (HTTP {status}).")
            raise TransientError(f"Connexion refusée (HTTP {status}), nouvel essai ({self._suspect_auth_failures}/{SUSPECT_AUTH_THRESHOLD}).")
        raise TransientError(f"Connexion impossible (HTTP {status}).")

    # ----------------------------------------------------------------- erreurs

    async def _guard(self, operation: str, call: Callable[[], Awaitable[Any]], *, command: bool = False) -> Any:
        try:
            return await call()
        except BackendError as exc:
            self._log(operation, exc, "erreur normalisée")
            raise
        except (ClientError, TimeoutError) as exc:
            error = TransientError(f"{type(exc).__name__}: {exc}")
            self._log(operation, exc, "panne passagère")
            raise error from exc
        except Exception as exc:  # noqa: BLE001 - traduit puis relève
            self._log(operation, exc, "erreur inattendue")
            raise BackendError(f"{type(exc).__name__}: {exc}") from exc

    def _log(self, operation: str, exc: Exception, classified: str) -> None:
        record = FailureRecord(
            at=datetime.now(UTC), operation=operation, error_type=type(exc).__name__, message=str(exc),
            classified_as=classified, consecutive_suspect=self._suspect_auth_failures,
        )
        self.failure_log.append(record)
        _LOGGER.warning("%s : %s a échoué (%s: %s) -> %s", record.at.isoformat(timespec="seconds"), operation,
                        record.error_type, record.message, classified)


def _retry_after(headers: Mapping[str, str]) -> float:
    try:
        return float(headers.get("Retry-After", RATE_LIMIT_RETRY_SECONDS))
    except (TypeError, ValueError):
        return RATE_LIMIT_RETRY_SECONDS
