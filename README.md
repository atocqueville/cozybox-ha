# cozybox-ha

Intégration Home Assistant (domaine `cozybox`) pour les radiateurs électriques Atlantic Divali rattachés à la
Cozybox. Elle parle à l'API de l'application Atlantic Cozytouch (`apis.groupe-atlantic.com`, routes `/magellan`),
avec le même compte que l'app. Les radiateurs gardent leur partie intelligente : l'intégration affiche et édite
leur programme, change leur mode et pilote un mode vacances global.

## Fonctions

- **Programme** : lecture et édition des 7 jours (présence jour, absence, présence nuit ; au quart d'heure, 8 changements par
  jour au maximum, 1 h au moins entre deux), températures de chaque niveau.
- **Mode** : Manuel (consigne forcée), Programme, Arrêt.
- **Vacances** : une seule absence pour tous les radiateurs, avec date de retour obligatoire. L'absence est écrite dans
  le radiateur, qui reprend seul son programme à la date de retour, même si Home Assistant est arrêté. La sortie
  anticipée ramène toujours en mode Programme. Pendant les vacances, les changements de mode et de consigne sont refusés.
- **Options** par radiateur : réaction à la présence, détection de fenêtre ouverte, planning adaptatif, anticipation de chauffe.
- **Cartes Lovelace** fournies par l'intégration (aucune ressource à ajouter) : `cozybox-schedule-card`,
  `cozybox-room-card`, `cozybox-holiday-card`.

## Entités et services

Par radiateur : `climate` (mode, consigne, programme en attribut), `select` (mode de pilotage), `number` (température de
chaque niveau), `switch` (options). Une seule entité `binary_sensor` « Mode vacances ».

Services : `cozybox.set_schedule` (jours à remplacer, chaque jour couvert de 00:00 à 24:00 avec un `level` par plage),
`cozybox.start_holiday` (`until`), `cozybox.stop_holiday`.

## Installation

**Avec HACS** (mises à jour en un clic) : HACS > menu ⋮ > Dépôts personnalisés > `https://github.com/atocqueville/cozybox-ha`,
catégorie « Intégration » > Télécharger, puis redémarrer Home Assistant. HACS ne sait installer qu'un dépôt public.

**À la main** : copier `custom_components/cozybox/` dans la configuration de Home Assistant, puis redémarrer.

Ensuite : Paramètres > Appareils et services > Ajouter une intégration > « Cozybox », avec l'e-mail et le mot de passe
Cozytouch. Les radiateurs sont repris de la Cozybox du compte ; donnez-leur une zone (pièce) dans Home Assistant pour que
leur nom soit lisible.

Tableau de bord d'exemple : `dashboards/chauffage.yaml` (vue Gestion, puis une vue de programme par radiateur ; une carte `cozybox-room-card` par
radiateur, à adapter avec vos entités).

## Code

```
custom_components/cozybox/
  models.py                    modèle normalisé (Radiator, RadiatorState, ProgramSpec, WeekSchedule...)
  backend.py                   interface RadiatorBackend et erreurs normalisées
  backends/magellan.py         client de l'API de l'app : authentification, lecture, écriture suivie, journal d'échecs
  backends/magellan_mapping.py traduction capacités <-> modèle (pur Python, testé sur un export réel masqué)
  holiday.py                   mode vacances (indépendant de Home Assistant)
  coordinator.py, climate.py, number.py, select.py, switch.py, binary_sensor.py   couche Home Assistant
  frontend/                    cartes Lovelace
tests/                         pytest (modèle, mapping, backend, vacances) et un test JS de la grille (node)
tools/                         export et essais en ligne de commande (voir plus bas)
```

```bash
uv run --group dev pytest -q          # tests Python
node tests/js/schedule_card.test.mjs  # test JS de la grille
```

## Environnement de dev (HA en Docker)

```bash
docker compose up -d        # http://localhost:8123
docker compose logs -f
docker compose restart      # après une modification du code ; le cache des cartes suit la version de manifest.json : l'incrémenter si le JavaScript change
```

`.ha-config/` (config et base de HA) est ignoré par git ; les logs de `custom_components.cozybox` sont en debug.
Le tableau de bord est en mode YAML (`dashboards/chauffage.yaml`) : l'éditeur graphique de HA y est désactivé.

## Outils

Les identifiants passent par des variables d'environnement, jamais en argument ni dans un fichier suivi par git :

```bash
export COZYTOUCH_USERNAME='ton-email-cozytouch'
read -s COZYTOUCH_PASSWORD && export COZYTOUCH_PASSWORD
```

- `uv run tools/magellan_export.py --label mon-export` : export en lecture seule (écrit `exports/<label>/{raw,redacted}/` ;
  ne partager que `redacted/`).
- `uv run tools/magellan_experiment.py show|diff|snapshot|...` : lecture décodée et comparaison à un relevé d'origine ;
  les autres sous-commandes **écrivent** dans le radiateur (voir l'aide du fichier). Une seule connexion par exécution.

`exports/` et `captures/` contiennent des données personnelles (adresse, identifiants, numéros de série) : ils sont ignorés par git.

## Limites connues

- Pas de flux d'événements : l'état est interrogé toutes les 30 s et relu juste après chaque commande.
- L'indicateur de disponibilité de l'API n'est pas fiable pour tous les radiateurs (il peut rester à « hors ligne » alors que
  le radiateur répond) : il est ignoré quand il n'a jamais été renseigné.
- Pas de jeton de rafraîchissement : reconnexion complète à l'expiration. Le journal d'échecs (diagnostics) sert à repérer une
  éventuelle perte d'authentification à long terme.
