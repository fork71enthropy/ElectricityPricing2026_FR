"""Collecte RTE éCO2mix (temps réel, un point par quart d'heure) -> table GenerationMix.

Extract   : fetch_eco2mix  -> liste de dicts JSON bruts (API ODRÉ, gratuite, sans clé)
Transform : build_rows     -> objets GenerationMix (noms de colonnes anglais, UTC)
Load      : save_mix       -> upsert en masse
"""
import logging
from datetime import date, datetime, time, timedelta
from typing import List
from zoneinfo import ZoneInfo

import requests

from apps.data_collection.models import GenerationMix

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
ECO2MIX_URL = (
    "https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
    "eco2mix-national-tr/records"
)
# nom du champ chez RTE -> nom de la colonne chez nous
FIELD_MAP = {
    "consommation": "consumption_mw",
    "prevision_j": "forecast_mw",
    "nucleaire": "nuclear_mw",
    "eolien": "wind_mw",
    "solaire": "solar_mw",
    "hydraulique": "hydro_mw",
    "gaz": "gas_mw",
    "charbon": "coal_mw",
    "fioul": "oil_mw",
    "bioenergies": "bioenergy_mw",
    "taux_co2": "co2_g_per_kwh",
}
PAGE_SIZE = 100   # plafond de l'API par requête (un jour = 96 quarts d'heure max)


# ---------------------------------------------------------------- Extract
def fetch_eco2mix_day(day: date) -> List[dict]:
    """Toutes les mesures d'une journée (heure de Paris) où la consommation est connue."""
    start = datetime.combine(day, time.min, tzinfo=PARIS)
    end = start + timedelta(days=1)
    params = {
        "select": ",".join(["date_heure", *FIELD_MAP]),
        "where": (f'date_heure >= "{start.isoformat()}" and date_heure < "{end.isoformat()}" '
                  "and consommation is not null"),
        "order_by": "date_heure",
        "limit": PAGE_SIZE,
    }
    response = requests.get(ECO2MIX_URL, params=params, timeout=30)
    response.raise_for_status()
    return response.json()["results"]


# -------------------------------------------------------------- Transform
def build_rows(records: List[dict]) -> List[GenerationMix]:
    rows = []
    for r in records:
        values = {ours: r.get(theirs) for theirs, ours in FIELD_MAP.items()}
        rows.append(GenerationMix(
            bidding_zone="FR",
            timestamp=datetime.fromisoformat(r["date_heure"]),
            **values,
        ))
    return rows


# ------------------------------------------------------------------- Load
def save_mix(rows: List[GenerationMix]) -> int:
    if not rows:
        return 0
    GenerationMix.objects.bulk_create(
        rows,
        update_conflicts=True,
        unique_fields=["bidding_zone", "timestamp"],
        update_fields=[*FIELD_MAP.values(), "source", "ingested_at"],
        batch_size=5000,
    )
    return len(rows)


# --------------------------------------------------------------- Pipeline
def collect_eco2mix(start: date, end: date) -> int:
    """Collecte les jours [start, end[ (un appel API par jour). Relançable sans doublon."""
    total = 0
    day = start
    while day < end:
        saved = save_mix(build_rows(fetch_eco2mix_day(day)))
        logger.info("éCO2mix %s : %d points", day, saved)
        total += saved
        day += timedelta(days=1)
    return total
