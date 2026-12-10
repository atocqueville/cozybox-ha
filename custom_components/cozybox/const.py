"""Constantes de l'intégration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "cozybox"

# API de l'application Atlantic Cozytouch. Le client est l'identifiant public embarqué dans l'application mobile
# (en-tête Basic de /users/token) ; repris du paquet pyoverkiz. S'il change un jour, la connexion échouera en
# 400/401 : il faudra alors le mettre à jour ici.
COZYTOUCH_API = 'https://apis.groupe-atlantic.com'
COZYTOUCH_CLIENT_ID = 'Q3RfMUpWeVRtSUxYOEllZkE3YVVOQmpGblpVYToyRWNORHpfZHkzNDJVSnFvMlo3cFNKTnZVdjBh'

UPDATE_INTERVAL = timedelta(seconds=30)
STORAGE_VERSION = 1

SERVICE_START_HOLIDAY = "start_holiday"
SERVICE_STOP_HOLIDAY = "stop_holiday"
SERVICE_SET_SCHEDULE = "set_schedule"
ATTR_UNTIL = "until"
ATTR_SCHEDULE = "schedule"
