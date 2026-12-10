"""Export en LECTURE SEULE de l'API « magellan » de l'app Atlantic Cozytouch.

C'est l'API que l'app mobile utilise (apis.groupe-atlantic.com) : c'est là que vivent la CozyBox et
ses radiateurs.

Ne fait que la connexion et des requêtes GET. Aucune commande, aucune écriture.

Identifiants : variables d'environnement COZYTOUCH_USERNAME et COZYTOUCH_PASSWORD (jamais en argument).

    uv run tools/magellan_export.py --label magellan-1

Sorties :
    exports/<label>/raw/*.json        réponses brutes (données personnelles, ne pas partager)
    exports/<label>/redacted/*.json   mêmes réponses, adresse / numéros de série / identifiants masqués
Une seule connexion est faite (des connexions refusées répétées peuvent bloquer le compte).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # pour importer custom_components

# Champs qui identifient la personne ou le logement (noms de clés, quelle que soit la profondeur).
PII_KEYS = {
    "address", "addressLine1", "addressLine2", "city", "postalCode", "country", "countryCode", "latitude",
    "longitude", "timezone", "email", "phoneNumber", "firstName", "lastName", "password", "token", "accessToken",
    "jwt", "numberOfPersons", "setupBuildingDate", "ssid", "wifiSsid", "mac", "macAddress", "ip", "ipAddress",
}
# Clés dont la valeur est un numéro de série / identifiant de box : remplacé par un pseudonyme stable,
# pour pouvoir comparer deux exports sans exposer le numéro.
SERIAL_KEYS = {"gatewaySerialNumber", "serialNumber", "setupId", "gatewayId"}
# 12 chiffres groupés par 4 (ex. identifiant imprimé sur la box), avec ou sans préfixe « GA ».
BOX_ID = re.compile(r"(?:GA[- ]?)?\b\d{4}[ -]?\d{4}[ -]?\d{4}\b")


def pseudonym(value: Any) -> str:
    return "ID" + hashlib.sha256(str(value).encode()).hexdigest()[:8]


def redact(node: Any) -> Any:
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key in PII_KEYS and value not in (None, ""):
                out[key] = "<masqué>"
            elif key in SERIAL_KEYS and value not in (None, ""):
                out[key] = pseudonym(value)
            else:
                out[key] = redact(value)
        return out
    if isinstance(node, list):
        return [redact(item) for item in node]
    if isinstance(node, str):
        return BOX_ID.sub(lambda m: pseudonym(m.group(0)), node)
    return node


def save(directory: Path, name: str, data: Any) -> None:
    (directory / "raw").mkdir(parents=True, exist_ok=True)
    (directory / "redacted").mkdir(parents=True, exist_ok=True)
    dump = lambda payload: json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True)  # noqa: E731
    (directory / "raw" / f"{name}.json").write_text(dump(data), encoding="utf-8")
    (directory / "redacted" / f"{name}.json").write_text(dump(redact(data)), encoding="utf-8")


async def run(label: str) -> int:
    import aiohttp
    from custom_components.cozybox.const import COZYTOUCH_API as COZYTOUCH_ATLANTIC_API, COZYTOUCH_CLIENT_ID

    username = os.environ.get("COZYTOUCH_USERNAME")
    password = os.environ.get("COZYTOUCH_PASSWORD")
    if not username or not password:
        print("Définis COZYTOUCH_USERNAME et COZYTOUCH_PASSWORD (voir le README).", file=sys.stderr)
        return 2

    out = Path("exports") / label
    failures: list[str] = []
    timeout = aiohttp.ClientTimeout(total=30)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        # Connexion (une seule). Le préfixe GA-PRIVATEPERSON/ est celui de l'app.
        async with session.post(
            f"{COZYTOUCH_ATLANTIC_API}/users/token",
            data={"grant_type": "password", "scope": "openid", "username": f"GA-PRIVATEPERSON/{username}", "password": password},
            headers={"Authorization": f"Basic {COZYTOUCH_CLIENT_ID}"},
        ) as response:
            body = await response.json(content_type=None)
            if response.status != 200 or "access_token" not in body:
                # On n'affiche que le code d'erreur de l'API, jamais le corps entier.
                print(f"Connexion refusée (HTTP {response.status}, erreur : {body.get('error') if isinstance(body, dict) else '?'}).", file=sys.stderr)
                return 1
            token = body["access_token"]
        print(f"Connecté (API magellan). Export vers {out}/")
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        async def fetch(name: str, path: str) -> Any | None:
            try:
                async with session.get(f"{COZYTOUCH_ATLANTIC_API}{path}", headers=headers) as response:
                    if response.status != 200:
                        raise RuntimeError(f"HTTP {response.status}")
                    data = await response.json(content_type=None)
            except Exception as err:  # noqa: BLE001 - un endpoint en échec ne doit pas tout arrêter
                failures.append(f"{name} ({path}): {type(err).__name__}: {err}")
                print(f"  ✗ {name}")
                return None
            save(out, name, data)
            print(f"  ✓ {name}")
            return data

        setup = await fetch("setupviewv2", "/magellan/cozytouch/setupviewv2")
        await fetch("productmodels_capabilities", "/magellan/productmodels/capabilities")

        # État détaillé de chaque appareil (lecture) : capacités avec leurs valeurs.
        devices = []
        if isinstance(setup, list) and setup and isinstance(setup[0], dict):
            devices = setup[0].get("devices", [])
        for device in devices:
            device_id = device.get("deviceId")
            if device_id is not None:
                await fetch(f"capabilities_{device_id}", f"/magellan/capabilities/?deviceId={device_id}")

    save(out, "_summary", {
        "label": label,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "device_count": len(devices),
        "failures": failures,
    })
    print(f"\n{len(devices)} appareil(s), {len(failures)} échec(s).")
    for failure in failures:
        print("  -", failure)
    print(f"Partage uniquement {out}/redacted/ (jamais raw/).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", required=True, help="nom du dossier d'export, ex. magellan-1")
    return asyncio.run(run(parser.parse_args().label))


if __name__ == "__main__":
    raise SystemExit(main())
