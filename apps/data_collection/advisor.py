"""Agent de décision, niveau 1 : transformer une courbe de prix en une action.

Entrée  : les prix day-ahead d'une journée (table SpotPrice).
Sortie  : un dict « recommandation » prêt à afficher ou à envoyer :
          - le meilleur créneau pour lancer une consommation flexible,
          - les plages à éviter,
          - l'économie estimée pour une charge de référence,
          - une phrase courte, actionnable.

Tout le calcul (fonction `build_advice`) est pur : pas de base de données,
pas de réseau. On peut donc le tester avec une simple liste de prix.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo
import os

PARIS = ZoneInfo("Europe/Paris")
UTC = ZoneInfo("UTC")
STEP = timedelta(minutes=15)          # grille commune : le quart d'heure

# Paramètres réglables par variables d'environnement (Railway > Variables)
WINDOW_HOURS = float(os.getenv("ADVICE_WINDOW_HOURS", "3"))   # durée de la conso à placer
LOAD_KWH = float(os.getenv("ADVICE_LOAD_KWH", "10"))          # énergie de la conso de référence
MAX_AVOID_RANGES = 3                                          # on ne liste que les 3 pires plages


@dataclass
class Slot:
    start: datetime   # heure de Paris
    end: datetime
    price: float      # €/MWh


# ---------------------------------------------------------------- outils
def _to_quarter_hours(slots: List[Slot]) -> List[Slot]:
    """Découpe tout en quarts d'heure.

    Avant le 1er oct. 2025 les prix sont horaires, après ils sont au quart d'heure.
    Comme une couche réseau qui ramène des paquets de tailles différentes à une
    même MTU, on ramène tout à 15 min : une fenêtre de 3 h = toujours 12 cases.
    """
    out = []
    for s in slots:
        # calcul en UTC : en heure de Paris, « + 15 min » se tromperait au changement d'heure
        t, end = s.start.astimezone(UTC), s.end.astimezone(UTC)
        while t < end:
            out.append(Slot(t, t + STEP, s.price))
            t += STEP
    return out


def _percentile(values: List[float], q: float) -> float:
    """Percentile par interpolation linéaire (même résultat que numpy par défaut)."""
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def _merge(slots: List[Slot]) -> List[dict]:
    """Fusionne les quarts d'heure qui se touchent en plages (comme on agrège
    des sous-réseaux contigus en une seule route)."""
    ranges = []
    for s in slots:
        if ranges and ranges[-1]["end"] == s.start:
            r = ranges[-1]
            r["end"] = s.end
            r["prices"].append(s.price)
        else:
            ranges.append({"start": s.start, "end": s.end, "prices": [s.price]})
    for r in ranges:
        r["avg"] = sum(r["prices"]) / len(r["prices"])
        del r["prices"]
    return ranges


def _windows(q: List[Slot], n: int):
    """Fenêtre glissante de n quarts d'heure : renvoie (indice, prix moyen) pour
    chaque position. Somme glissante O(n) : on ajoute la case qui entre et on
    retire celle qui sort, comme le buffer circulaire d'une fenêtre TCP."""
    total = sum(s.price for s in q[:n])
    yield 0, total / n
    for i in range(1, len(q) - n + 1):
        total += q[i + n - 1].price - q[i - 1].price
        yield i, total / n


def _hm(dt: datetime, is_end: bool = False) -> str:
    """'14:00' en heure de Paris ; une fin de plage à minuit s'affiche '24:00'."""
    local = dt.astimezone(PARIS).strftime("%H:%M")
    return "24:00" if is_end and local == "00:00" else local


def _range(r_start: datetime, r_end: datetime) -> str:
    return f"{_hm(r_start)}–{_hm(r_end, is_end=True)}"


# ------------------------------------------------------------ le cerveau
def build_advice(day: date, slots: List[Slot],
                 window_hours: float = WINDOW_HOURS,
                 load_kwh: float = LOAD_KWH) -> Optional[dict]:
    """Calcule la recommandation d'une journée. None si aucun prix."""
    if not slots:
        return None
    q = _to_quarter_hours(sorted(slots, key=lambda s: s.start))
    prices = [s.price for s in q]
    n = max(1, min(int(window_hours * 4), len(q)))

    # 1. Meilleure et pire fenêtre de `window_hours` heures d'affilée
    scores = list(_windows(q, n))
    best_i, best_avg = min(scores, key=lambda t: t[1])
    worst_i, worst_avg = max(scores, key=lambda t: t[1])
    day_avg = sum(prices) / len(prices)

    # 2. Classes de prix : quart le moins cher / quart le plus cher de la journée
    p25, p75 = _percentile(prices, 0.25), _percentile(prices, 0.75)
    cheap = _merge([s for s in q if s.price <= p25])
    expensive = _merge([s for s in q if s.price >= p75])
    # on garde les plages chères qui coûtent le plus (prix moyen x durée)
    expensive.sort(key=lambda r: r["avg"] * (r["end"] - r["start"]).total_seconds(), reverse=True)
    avoid = sorted(expensive[:MAX_AVOID_RANGES], key=lambda r: r["start"])
    negative = _merge([s for s in q if s.price < 0])

    # 3. Économie : la même conso placée au meilleur moment plutôt qu'au pire,
    #    ou plutôt qu'à un moment « moyen ». Prix spot = part énergie seulement.
    mwh = load_kwh / 1000
    save_vs_worst = (worst_avg - best_avg) * mwh
    save_vs_avg = (day_avg - best_avg) * mwh

    best = {"start": q[best_i].start, "end": q[best_i + n - 1].end, "avg": best_avg}
    worst = {"start": q[worst_i].start, "end": q[worst_i + n - 1].end, "avg": worst_avg}

    # 4. La phrase à envoyer : ce qu'il faut FAIRE, pas une courbe
    headline = f"Lance tes usages flexibles entre {_range(best['start'], best['end'])}"
    if negative:
        headline += " (prix négatifs : le réseau paie pour consommer)"
    if avoid:
        headline += f", évite {', '.join(_range(r['start'], r['end']) for r in avoid)}"
    headline += "."

    def fmt(r):
        return {"start": r["start"].astimezone(PARIS).isoformat(),
                "end": r["end"].astimezone(PARIS).isoformat(),
                "label": _range(r["start"], r["end"]),
                "avg_price": round(r["avg"], 2)}

    return {
        "date": day.isoformat(),
        "headline": headline,
        "best_window": fmt(best),
        "worst_window": fmt(worst),
        "cheap_ranges": [fmt(r) for r in cheap],
        "avoid_ranges": [fmt(r) for r in avoid],
        "negative_ranges": [fmt(r) for r in negative],
        "stats": {"avg": round(day_avg, 2), "min": round(min(prices), 2),
                  "max": round(max(prices), 2), "p25": round(p25, 2), "p75": round(p75, 2)},
        "savings": {"load_kwh": load_kwh, "window_hours": n / 4,
                    "vs_worst_eur": round(save_vs_worst, 2),
                    "vs_avg_eur": round(save_vs_avg, 2),
                    "spread_eur_mwh": round(worst_avg - best_avg, 2)},
        "slot_count": len(q),
    }


def now_status(advice: dict, now: Optional[datetime] = None) -> Optional[dict]:
    """Pour aujourd'hui : que faire MAINTENANT ? ('go', 'wait' ou 'avoid')."""
    now = (now or datetime.now(PARIS)).astimezone(PARIS)
    best = advice["best_window"]
    b_start, b_end = datetime.fromisoformat(best["start"]), datetime.fromisoformat(best["end"])
    in_range = lambda r: datetime.fromisoformat(r["start"]) <= now < datetime.fromisoformat(r["end"])

    if b_start <= now < b_end or any(in_range(r) for r in advice["negative_ranges"]):
        return {"state": "go", "text": f"C'est le moment : lance tes appareils jusqu'à {_hm(b_end, is_end=True) if b_start <= now < b_end else 'la fin de la plage'}."}
    if any(in_range(r) for r in advice["cheap_ranges"]):
        text = "Prix bas en ce moment : bon moment pour consommer"
        if now < b_start:
            text += f" (le plus bas reste {_hm(b_start)}–{_hm(b_end, is_end=True)})"
        return {"state": "go", "text": text + "."}
    nxt = _next_cheap(advice, now)
    if any(in_range(r) for r in advice["avoid_ranges"]):
        return {"state": "avoid", "text": "Heure chère : reporte ce qui peut attendre"
                + (f", prochain créneau bon marché à {nxt}." if nxt else " à demain.")}
    if now < b_start:
        return {"state": "wait", "text": f"Attends {_hm(b_start)} si tu peux : c'est le créneau le moins cher."}
    return {"state": "wait", "text": f"Prochain créneau bon marché à {nxt}." if nxt
            else "Le meilleur créneau est passé : regarde la recommandation de demain."}


def _next_cheap(advice: dict, now: datetime) -> Optional[str]:
    for r in advice["cheap_ranges"]:
        if datetime.fromisoformat(r["start"]) > now:
            return _hm(datetime.fromisoformat(r["start"]))
    return None


# ------------------------------------------------- accès base de données
def day_bounds(day: date):
    start = datetime.combine(day, time.min, tzinfo=PARIS)
    return start, datetime.combine(day + timedelta(days=1), time.min, tzinfo=PARIS)


def load_slots(day: date, zone: str = "FR") -> List[Slot]:
    """Lit les prix d'une journée dans SpotPrice (import local : advisor reste testable sans Django)."""
    from apps.data_collection.models import SpotPrice
    start, end = day_bounds(day)
    rows = (SpotPrice.objects
            .filter(bidding_zone=zone, start_date__gte=start, start_date__lt=end)
            .order_by("start_date")
            .values_list("start_date", "end_date", "price_eur_mwh"))
    return [Slot(s.astimezone(PARIS), e.astimezone(PARIS), p) for s, e, p in rows]


def is_complete(day: date, slots: List[Slot]) -> bool:
    """Journée complète ? (92, 96 ou 100 quarts d'heure selon le changement d'heure)."""
    start, end = day_bounds(day)
    expected = int((end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() // 900)
    return len(_to_quarter_hours(slots)) >= expected


def advice_for(day: date) -> Optional[dict]:
    return build_advice(day, load_slots(day))
