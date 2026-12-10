"""Expériences de COMMANDES sur un radiateur Zigbee (API « magellan » de l'app Cozytouch).

Ces commandes MODIFIENT le radiateur. Une expérience par exécution ; relevé d'origine obligatoire.

    uv run tools/magellan_experiment.py snapshot          # relève l'état d'origine (refuse d'écraser un relevé)
    uv run tools/magellan_experiment.py show              # état décodé (aucune commande)
    uv run tools/magellan_experiment.py diff              # état actuel vs relevé d'origine (aucune commande)
    uv run tools/magellan_experiment.py manual 20         # mode manuel + consigne
    uv run tools/magellan_experiment.py prog              # retour au mode programme
    uv run tools/magellan_experiment.py schedule-same     # réécrit le programme du dimanche tel que lu
    uv run tools/magellan_experiment.py schedule-test     # décale la 1re transition du dimanche de 30 min
    uv run tools/magellan_experiment.py schedule-restore  # remet les 7 jours du relevé d'origine
    uv run tools/magellan_experiment.py away-room 10      # absence de la pièce pendant 10 min (puis fin automatique ?)
    uv run tools/magellan_experiment.py away-off          # coupe l'absence de la pièce
    uv run tools/magellan_experiment.py raw ID VALEUR     # écrit une capacité brute (pour les inconnues)

Après chaque commande : changements de capacités observés pendant ~20 s, puis relecture complète.
Relevé d'origine : captures/bureau-original.json (dossier ignoré par git, données personnelles).
Identifiants : COZYTOUCH_USERNAME et COZYTOUCH_PASSWORD (variables d'environnement). Une seule connexion par exécution.
La pièce visée est celle qui porte le programme (capacité 100334) ; --device ID pour en choisir une autre.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # pour importer custom_components

# Capacités (identifiants vus dans l'export de l'app ; noms du catalogue).
C_OP_MODE = 7            # ROOM1_SystemOperatingMode : 0 Off, 1 Auto, 4 Heat
C_SETPOINT = 40          # ROOM1_SystemHeatSetpoint
C_NAME = 154             # ROOM1_Name
C_OVERRIDE_ON = 157      # ROOM1_OverrideSetpointActivation
C_SETPOINT_MODE = 184    # ROOM1_SystemSetpointMode : 0 BASIC, 1 PROG, 2 AUTO, 4 PROG_OFF
C_AMBIENT = 117
C_AWAY_DATE = 100260     # ROOM_DateAway [début, fin]
C_AWAY_STATUS = 100261   # ROOM_stAwayModeStatus : 0 désactivé, 1 activé, 2 planifié
C_LEVEL_ABSENCE = 100196  # [température, 0]
C_LEVEL_NIGHT = 100197
C_LEVEL_DAY = 100198
DAY_CAPS = {  # ROOM_OccupancyScheduleXxx
    "monday": 100334, "tuesday": 100335, "wednesday": 100336, "thursday": 100337,
    "friday": 100338, "saturday": 100339, "sunday": 100341,
}
LEVELS = {1: "présence jour", 2: "absence", 3: "présence nuit"}  # HYPOTHÈSE confirmée par l'app pour le mercredi

API = "https://apis.groupe-atlantic.com"
SNAPSHOT = Path(__file__).resolve().parent.parent / "captures" / "bureau-original.json"
WATCH_SECONDS = 20
POLL_SECONDS = 4


class Client:
    def __init__(self, session, token: str) -> None:
        self._s = session
        self._h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async def get(self, path: str) -> Any:
        async with self._s.get(f"{API}{path}", headers=self._h) as r:
            if r.status != 200:
                raise RuntimeError(f"GET {path} : HTTP {r.status}")
            return await r.json(content_type=None)

    async def write(self, device_id: int, capability: int, value: str) -> None:
        """Écrit une capacité puis suit l'exécution (états 1 attente, 2 en cours, 3 terminée)."""
        body = {"capabilityId": capability, "deviceId": device_id, "value": str(value)}
        async with self._s.post(f"{API}/magellan/executions/writecapability", headers=self._h, json=body) as r:
            payload = await r.json(content_type=None)
            if r.status != 201:
                raise RuntimeError(f"écriture refusée : HTTP {r.status} {payload}")
        execution = payload if isinstance(payload, (str, int)) else (payload.get("id") or payload.get("executionId"))
        if execution is None:
            print(f"  ? capacité {capability} = {value} : réponse inattendue {payload} (suivi impossible)")
            await asyncio.sleep(3)
            return
        for _ in range(8):
            await asyncio.sleep(1)
            state = await self.get(f"/magellan/executions/{execution}")
            code = state.get("state") if isinstance(state, dict) else state
            if code == 3:
                print(f"  ✓ écrit : capacité {capability} = {value}")
                return
        print(f"  ? capacité {capability} = {value} : exécution non confirmée après 8 s (état {code})")


def caps_of(device: dict) -> dict[int, Any]:
    return {c["capabilityId"]: c["value"] for c in device["capabilities"]}


async def find_room(client: Client, wanted: int | None) -> tuple[dict, dict[int, Any]]:
    setup = await client.get("/magellan/cozytouch/setupviewv2")
    for device in setup[0]["devices"]:
        caps = caps_of(device)
        if (wanted is None and DAY_CAPS["monday"] in caps) or device["deviceId"] == wanted:
            return device, caps
    raise SystemExit("Aucune pièce avec programme trouvée (voir --device).")


def parse(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def describe_schedule(caps: dict[int, Any]) -> dict[str, str]:
    temps = {1: parse(caps.get(C_LEVEL_DAY)), 2: parse(caps.get(C_LEVEL_ABSENCE)), 3: parse(caps.get(C_LEVEL_NIGHT))}
    out = {}
    for day, cap in DAY_CAPS.items():
        rows = [t for t in (parse(caps.get(cap)) or []) if t != [0, 0]]
        parts = []
        for minutes, level in rows:
            temp = (temps.get(level) or [None])[0]
            parts.append(f"{minutes // 60:02d}:{minutes % 60:02d} {LEVELS.get(level, f'état {level}')} ({temp}°C)")
        out[day] = "  ".join(parts) or "(vide)"
    return out


def show(caps: dict[int, Any]) -> None:
    mode = {0: "BASIC (manuel)", 1: "PROG", 2: "AUTO", 4: "PROG_OFF"}.get(int(float(caps.get(C_SETPOINT_MODE, -1))), "?")
    op = {0: "arrêt", 1: "auto", 4: "chauffage"}.get(int(float(caps.get(C_OP_MODE, -1))), "?")
    print(f"pièce {caps.get(C_NAME)} : fonctionnement {op}, mode {mode}, consigne {caps.get(C_SETPOINT)}, mesurée {caps.get(C_AMBIENT)}")
    print(f"forçage {caps.get(C_OVERRIDE_ON)} ; absence statut {caps.get(C_AWAY_STATUS)} dates {caps.get(C_AWAY_DATE)}")
    for day, text in describe_schedule(caps).items():
        print(f"  {day:10} {text}")


def changes(before: dict, after: dict, names: dict[int, str]) -> None:
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            print(f"   {key:7} {names.get(key, '?'):44} {str(before.get(key))[:70]}  ->  {str(after.get(key))[:70]}")


async def observe(client: Client, device_id: int, before: dict, names: dict[int, str]) -> None:
    for _ in range(WATCH_SECONDS // POLL_SECONDS):
        await asyncio.sleep(POLL_SECONDS)
        _, now = await find_room(client, device_id)
        print(f"   [relevé] {len([k for k in now if now[k] != before.get(k)])} capacité(s) différente(s)")
    _, after = await find_room(client, device_id)
    print("\n== changements de capacités (avant -> après)")
    changes(before, after, names)
    print()
    show(after)


def load_snapshot() -> dict[int, Any]:
    if not SNAPSHOT.exists():
        raise SystemExit("Pas de relevé d'origine : lance d'abord `snapshot`.")
    return {int(k): v for k, v in json.loads(SNAPSHOT.read_text()).items()}


async def run(args: argparse.Namespace) -> int:
    import aiohttp
    from custom_components.cozybox.const import COZYTOUCH_API as COZYTOUCH_ATLANTIC_API, COZYTOUCH_CLIENT_ID

    username, password = os.environ.get("COZYTOUCH_USERNAME"), os.environ.get("COZYTOUCH_PASSWORD")
    if not username or not password:
        print("Définis COZYTOUCH_USERNAME et COZYTOUCH_PASSWORD.", file=sys.stderr)
        return 2
    if args.command == "snapshot" and SNAPSHOT.exists():
        print(f"Le relevé existe déjà ({SNAPSHOT}) : je ne l'écrase pas.", file=sys.stderr)
        return 1

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        async with session.post(
            f"{COZYTOUCH_ATLANTIC_API}/users/token",
            data={"grant_type": "password", "scope": "openid", "username": f"GA-PRIVATEPERSON/{username}", "password": password},
            headers={"Authorization": f"Basic {COZYTOUCH_CLIENT_ID}"},
        ) as response:
            body = await response.json(content_type=None)
            if response.status != 200 or "access_token" not in body:
                print(f"Connexion refusée (HTTP {response.status}).", file=sys.stderr)
                return 1
        client = Client(session, body["access_token"])
        device, before = await find_room(client, args.device)
        device_id = device["deviceId"]
        print(f"Pièce {before.get(C_NAME)!r} (appareil {device_id}).\n")

        if args.command == "snapshot":
            SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
            SNAPSHOT.write_text(json.dumps(before, indent=1, sort_keys=True))
            print(f"Relevé écrit : {SNAPSHOT}\n")
            show(before)
            return 0
        if args.command == "show":
            show(before)
            return 0
        if args.command == "diff":
            changes(load_snapshot(), before, {})
            return 0

        load_snapshot()  # relevé d'origine obligatoire avant toute commande
        catalogue = await client.get("/magellan/productmodels/capabilities")
        names = {c.get("id", c.get("capabilityId")): c.get("name", "?") for c in catalogue}

        writes: list[tuple[int, str]] = []
        cmd = args.command
        if cmd == "manual":
            writes = [(C_SETPOINT_MODE, "0"), (C_SETPOINT, str(args.value))]
        elif cmd == "prog":
            writes = [(C_SETPOINT_MODE, "1")]
        elif cmd == "schedule-same":
            writes = [(DAY_CAPS["sunday"], json.dumps(parse(before[DAY_CAPS["sunday"]]), separators=(",", ":")))]
        elif cmd == "schedule-test":
            rows = parse(before[DAY_CAPS["sunday"]])
            rows[0] = [rows[0][0] + 30, rows[0][1]]
            writes = [(DAY_CAPS["sunday"], json.dumps(rows, separators=(",", ":")))]
        elif cmd == "schedule-restore":
            original = load_snapshot()
            writes = [(cap, original[cap] if isinstance(original[cap], str) else json.dumps(original[cap], separators=(",", ":")))
                      for cap in DAY_CAPS.values()]
        elif cmd == "away-room":
            start = int(time.time())
            writes = [(C_AWAY_DATE, f"[{start},{start + args.minutes * 60}]"), (C_AWAY_STATUS, "1")]
        elif cmd == "away-off":
            writes = [(C_AWAY_STATUS, "0"), (C_AWAY_DATE, "[0,0]")]
        elif cmd == "raw":
            writes = [(args.capability, args.value)]

        print("Commandes :")
        try:
            for capability, value in writes:
                await client.write(device_id, capability, value)
        except RuntimeError as err:
            print(f"  ✗ {err}")
        await observe(client, device_id, before, names)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", type=int, help="identifiant de la pièce (par défaut : celle qui porte un programme)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("snapshot", "show", "diff", "prog", "schedule-same", "schedule-test", "schedule-restore", "away-off"):
        sub.add_parser(name)
    manual = sub.add_parser("manual")
    manual.add_argument("value", type=float)
    away = sub.add_parser("away-room")
    away.add_argument("minutes", type=int)
    raw = sub.add_parser("raw")
    raw.add_argument("capability", type=int)
    raw.add_argument("value")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
