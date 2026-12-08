from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render

from apps.data_collection.models import SpotPrice

PARIS = ZoneInfo("Europe/Paris")


def _day_bounds(day: date):
    """Début et fin (exclue) d'une journée, heure de Paris."""
    start = datetime.combine(day, time.min, tzinfo=PARIS)
    return start, start + timedelta(days=1)


def prices_api(request):
    """GET /api/prices/?date=AAAA-MM-JJ  -> prix de la journée en JSON (défaut : aujourd'hui)."""
    raw = request.GET.get("date")
    try:
        day = date.fromisoformat(raw) if raw else datetime.now(PARIS).date()
    except ValueError:
        return JsonResponse({"error": "date invalide, format AAAA-MM-JJ"}, status=400)

    start, end = _day_bounds(day)
    rows = (SpotPrice.objects
            .filter(bidding_zone="FR", start_date__gte=start, start_date__lt=end)
            .order_by("start_date")
            .values("start_date", "end_date", "price_eur_mwh", "resolution"))

    data = [
        {
            "start": r["start_date"].astimezone(PARIS).isoformat(),
            "end": r["end_date"].astimezone(PARIS).isoformat(),
            "price": r["price_eur_mwh"],
            "resolution": r["resolution"],
        }
        for r in rows
    ]
    return JsonResponse({"date": day.isoformat(), "zone": "FR", "count": len(data), "prices": data})


def live_dashboard(request):
    """Page qui affiche les prix du jour et le créneau en cours."""
    return render(request, "data_collection/live.html")


# ------------------------------------------------------------------
# Temps réel : consommation et production RTE (éCO2mix, mis à jour toutes les 15 min)
# ------------------------------------------------------------------
ECO2MIX_URL = (
    "https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
    "eco2mix-national-tr/records"
)
MIX_FIELDS = ["nucleaire", "eolien", "solaire", "hydraulique", "gaz", "charbon", "fioul", "bioenergies"]
CACHE_SECONDS = 300   # on n'interroge RTE qu'une fois toutes les 5 min, quel que soit le nombre de visiteurs


def fetch_eco2mix(day: date) -> list:
    """Récupère les mesures éCO2mix d'une journée (une ligne par quart d'heure)."""
    start, end = _day_bounds(day)
    params = {
        "select": ",".join(["date_heure", "consommation", "prevision_j", "taux_co2", *MIX_FIELDS]),
        "where": (f'date_heure >= "{start.isoformat()}" and date_heure < "{end.isoformat()}" '
                  "and consommation is not null"),
        "order_by": "date_heure",
        "limit": 100,   # 96 quarts d'heure max par jour ; 100 = plafond de l'API
    }
    response = requests.get(ECO2MIX_URL, params=params, timeout=15)
    response.raise_for_status()
    return response.json()["results"]


def live_api(request):
    """GET /api/live/ -> consommation, prévision, mix et CO2 du jour (JSON)."""
    day = datetime.now(PARIS).date()
    key = f"eco2mix:{day.isoformat()}"
    records = cache.get(key)
    if records is None:
        try:
            raw = fetch_eco2mix(day)
        except (requests.RequestException, KeyError, ValueError) as exc:
            return JsonResponse({"error": f"éCO2mix indisponible : {exc}"}, status=502)
        records = [
            {
                "time": datetime.fromisoformat(r["date_heure"]).astimezone(PARIS).isoformat(),
                "consommation": r.get("consommation"),
                "prevision": r.get("prevision_j"),
                "co2": r.get("taux_co2"),
                "mix": {f: r.get(f) for f in MIX_FIELDS},
            }
            for r in raw
        ]
        cache.set(key, records, CACHE_SECONDS)
    return JsonResponse({"date": day.isoformat(), "count": len(records), "records": records})


# ------------------------------------------------------------------
# Agent de décision : l'action du jour (et de demain dès que les prix sont publiés)
# ------------------------------------------------------------------
from apps.data_collection.advisor import advice_for, now_status  # noqa: E402


def advice_api(request):
    """GET /api/advice/ -> {today: {...}|null, tomorrow: {...}|null}.

    Aujourd'hui : seulement les créneaux qui restent, plus « que faire maintenant ».
    Demain : la journée entière (disponible après la publication vers 13 h).
    """
    now = datetime.now(PARIS)
    today = advice_for(now.date(), now=now)
    if today:
        today["now"] = now_status(today, now)
    tomorrow = advice_for(now.date() + timedelta(days=1))
    return JsonResponse({"today": today, "tomorrow": tomorrow})
