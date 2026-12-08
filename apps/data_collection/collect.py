"""Collecte des prix day-ahead ENTSO-E et chargement dans PostgreSQL.

Extract : fetch_prices  -> pd.Series brute
Transform : build_rows  -> objets SpotPrice propres (bonne résolution, bonne end_date)
Load : save_prices      -> upsert en masse
"""
import logging
import os
from datetime import date, timedelta
from typing import List, Optional

import pandas as pd
from entsoe import EntsoePandasClient
from entsoe.exceptions import NoMatchingDataError

from apps.data_collection.models import SpotPrice

logger = logging.getLogger(__name__)

PARIS = "Europe/Paris"
BIDDING_ZONE = "FR"
SOURCE = "entsoe"
# Le day-ahead européen passe de 60 min à 15 min pour la livraison du 1er octobre 2025
MTU_15MIN_GOLIVE = pd.Timestamp("2025-10-01", tz=PARIS)


# ---------------------------------------------------------------- Extract
def get_client() -> EntsoePandasClient:
    """Crée le client ENTSO-E (timeout 60 s ; la librairie réessaie 3 fois)."""
    return EntsoePandasClient(api_key=os.getenv("ENTSOE_API_KEY"), timeout=60)


def fetch_prices(start: date, end: date,
                 client: Optional[EntsoePandasClient] = None) -> pd.Series:
    """Prix day-ahead FR pour les jours [start, end[ (end EXCLU), heure de Paris."""
    if start >= end:
        raise ValueError(f"start ({start}) doit être avant end ({end})")

    client = client or get_client()
    ts_start = pd.Timestamp(start, tz=PARIS)
    ts_end = pd.Timestamp(end, tz=PARIS)

    try:
        prices = client.query_day_ahead_prices(BIDDING_ZONE, start=ts_start, end=ts_end)
    except NoMatchingDataError:
        logger.warning("Aucun prix publié entre %s et %s", start, end)
        return pd.Series(dtype="float64", name="price_eur_mwh")

    prices = prices[prices.index < ts_end]   # rend la borne de fin exclusive
    prices.name = "price_eur_mwh"
    logger.info("%d prix récupérés (%s -> %s)", len(prices), start, end)
    return prices


# -------------------------------------------------------------- Transform
def build_rows(prices: pd.Series) -> List[SpotPrice]:
    """Transforme la Series en objets SpotPrice (non encore sauvegardés)."""
    rows = []
    for ts, price in prices.dropna().items():
        if ts < MTU_15MIN_GOLIVE:
            duration, resolution = pd.Timedelta(minutes=60), SpotPrice.Resolution.PT60M
        else:
            duration, resolution = pd.Timedelta(minutes=15), SpotPrice.Resolution.PT15M
        rows.append(SpotPrice(
            bidding_zone=BIDDING_ZONE,
            start_date=ts.to_pydatetime(),
            end_date=(ts + duration).to_pydatetime(),
            resolution=resolution,
            price_eur_mwh=float(price),
            source=SOURCE,
        ))
    return rows


# ------------------------------------------------------------------- Load
def save_prices(prices: pd.Series) -> int:
    """Upsert : insère les nouveaux créneaux, met à jour ceux qui existent déjà."""
    rows = build_rows(prices)
    if not rows:
        return 0
    SpotPrice.objects.bulk_create(
        rows,
        update_conflicts=True,
        unique_fields=["bidding_zone", "start_date"],
        update_fields=["end_date", "resolution", "price_eur_mwh", "source", "ingested_at"],
        batch_size=5000,
    )
    return len(rows)


# -------------------------------------------------------------- Pipelines
def collect(start: date, end: date) -> int:
    """Récupère et enregistre les prix des jours [start, end[."""
    prices = fetch_prices(start, end)
    saved = save_prices(prices)
    logger.info("%d créneaux enregistrés (%s -> %s)", saved, start, end)
    return saved


def collect_day_ahead() -> int:
    """Aujourd'hui + demain (demain est publié vers 13 h). Relancer ne crée pas de doublon."""
    today = date.today()
    return collect(today, today + timedelta(days=2))
