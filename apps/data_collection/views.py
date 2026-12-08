from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.http import JsonResponse
from django.shortcuts import render

from apps.data_collection.models import GenerationMix, SpotPrice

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
# Temps réel : consommation et production RTE, lues dans la table GenerationMix
# (remplie toutes les 15 min par `python3 manage.py collect_eco2mix`)
# ------------------------------------------------------------------
# colonne en base -> clé attendue par live.html
MIX_KEYS = {
    "nuclear_mw": "nucleaire", "wind_mw": "eolien", "solar_mw": "solaire",
    "hydro_mw": "hydraulique", "gas_mw": "gaz", "coal_mw": "charbon",
    "oil_mw": "fioul", "bioenergy_mw": "bioenergies",
}


def live_api(request):
    """GET /api/live/ -> consommation, prévision, mix et CO2 du jour (JSON), depuis la base."""
    day = datetime.now(PARIS).date()
    start, end = _day_bounds(day)
    rows = GenerationMix.objects.filter(
        bidding_zone="FR", timestamp__gte=start, timestamp__lt=end,
    ).order_by("timestamp")
    records = [
        {
            "time": r.timestamp.astimezone(PARIS).isoformat(),
            "consommation": r.consumption_mw,
            "prevision": r.forecast_mw,
            "co2": r.co2_g_per_kwh,
            "mix": {key: getattr(r, col) for col, key in MIX_KEYS.items()},
        }
        for r in rows
    ]
    return JsonResponse({"date": day.isoformat(), "count": len(records), "records": records})
