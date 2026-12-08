"""Agent de décision, niveau 1 : transformer une courbe de prix en une action.

Entrée  : les prix day-ahead d'une journée (table SpotPrice).
Sortie  : un dict « recommandation » prêt à afficher ou à envoyer :
          - une action courte (« Attendez 22:45 pour consommer »),
          - le meilleur créneau pour une consommation flexible,
          - les plages à éviter,
          - l'économie estimée pour une charge de référence (en € et en %).

Pour aujourd'hui, on ne regarde que les créneaux QUI RESTENT : recommander
02:30 à midi ne sert à rien.

Tout le calcul (`build_advice`, `now_status`) est pur : pas de base de données,
pas de réseau. On peut le tester avec une simple liste de prix.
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
MAX_GAP = timedelta(minutes=30)       # deux plages chères séparées de <= 30 min = une seule plage


@dataclass
class Slot:
    start: datetime
    end: datetime
    price: float      # €/MWh


# ---------------------------------------------------------------- outils
def _to_quarter_hours(slots: List[Slot]) -> List[Slot]:
    """Découpe tout en quarts d'heure (en UTC).

    Avant le 1er oct. 2025 les prix sont horaires, après ils sont au quart d'heure.
    Comme une couche réseau qui ramène des paquets de tailles différentes à une
    même MTU, on ramène tout à 15 min : une fenêtre de 3 h = toujours 12 cases.
    Calcul en UTC : en heure de Paris, « + 15 min » se tromperait au changement d'heure.
    """
    out = []
    for s in slots:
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


def _merge(slots: List[Slot], max_gap: timedelta = timedelta(0)) -> List[dict]:
    """Fusionne les quarts d'heure proches en plages.

    Comme l'agrégation de routes : deux sous-réseaux voisins deviennent une seule
    route. Avec max_gap > 0 on « bouche les trous » : 16:00–16:15 un peu moins cher
    au milieu de 15:15–20:15 ne coupe plus la plage en deux.
    """
    ranges = []
    for s in slots:
        if ranges and s.start - ranges[-1]["end"] <= max_gap:
            ranges[-1]["end"] = s.end
            ranges[-1]["prices"].append(s.price)
        else:
            ranges.append({"start": s.start, "end": s.end, "prices": [s.price]})
    for r in ranges:
        r["avg"] = sum(r["prices"]) / len(r["prices"])
        del r["prices"]
    return ranges


def _windows(q: List[Slot], n: int):
    """Fenêtre glissante de n quarts d'heure : (indice, prix moyen) pour chaque
    position. Somme glissante O(n) : on ajoute la case qui entre et on retire
    celle qui sort, comme le buffer circulaire d'une fenêtre TCP."""
    total = sum(s.price for s in q[:n])
    yield 0, total / n
    for i in range(1, len(q) - n + 1):
        total += q[i + n - 1].price - q[i - 1].price
        yield i, total / n


def hm(dt: datetime, is_end: bool = False) -> str:
    """'14:00' en heure de Paris ; une fin de plage à minuit s'affiche '24:00'."""
    local = dt.astimezone(PARIS).strftime("%H:%M")
    return "24:00" if is_end and local == "00:00" else local


def _label(start: datetime, end: datetime) -> str:
    return f"{hm(start)}–{hm(end, is_end=True)}"


def _iso(dt) -> datetime:
    return datetime.fromisoformat(dt) if isinstance(dt, str) else dt


# ------------------------------------------------------------ le cerveau
def build_advice(day: date, slots: List[Slot], now: Optional[datetime] = None,
                 window_hours: float = WINDOW_HOURS,
                 load_kwh: float = LOAD_KWH) -> Optional[dict]:
    """Calcule la recommandation d'une journée.

    now : si donné (cas d'aujourd'hui), seuls les créneaux pas encore terminés
          comptent pour le meilleur créneau, le pire et les plages à éviter.
    Renvoie None s'il n'y a aucun prix ou plus aucun créneau à venir.
    """
    if not slots:
        return None
    day_q = _to_quarter_hours(sorted(slots, key=lambda s: s.start))
    q = [s for s in day_q if now is None or s.end > now]      # créneaux restants
    if not q:
        return None

    # Les seuils « cher / pas cher » se calculent sur toute la journée :
    # un prix est cher par rapport au marché du jour, pas au reste de l'après-midi.
    day_prices = [s.price for s in day_q]
    p25, p75 = _percentile(day_prices, 0.25), _percentile(day_prices, 0.75)
    day_avg = sum(day_prices) / len(day_prices)

    # 1. Meilleure et pire fenêtre de `window_hours` heures d'affilée (parmi les restantes)
    n = max(1, min(int(window_hours * 4), len(q)))
    scores = list(_windows(q, n))
    best_i, best_avg = min(scores, key=lambda t: t[1])
    worst_i, worst_avg = max(scores, key=lambda t: t[1])
    best = {"start": q[best_i].start, "end": q[best_i + n - 1].end, "avg": best_avg}
    worst = {"start": q[worst_i].start, "end": q[worst_i + n - 1].end, "avg": worst_avg}

    # 2. Plages bon marché, plages à éviter (trous de <= 30 min bouchés), prix négatifs
    cheap = _merge([s for s in q if s.price <= p25])
    expensive = _merge([s for s in q if s.price >= p75], max_gap=MAX_GAP)
    expensive.sort(key=lambda r: r["avg"] * (r["end"] - r["start"]).total_seconds(), reverse=True)
    avoid = sorted(expensive[:MAX_AVOID_RANGES], key=lambda r: r["start"])
    negative = _merge([s for s in q if s.price < 0])

    # 3. Économie : la même conso au meilleur moment plutôt qu'au pire.
    #    Prix spot = part énergie seulement (hors taxes et acheminement).
    mwh = load_kwh / 1000
    save_vs_worst = (worst_avg - best_avg) * mwh
    save_vs_avg = (day_avg - best_avg) * mwh
    # en % seulement si les deux prix sont positifs (sinon « -109 % » ne veut rien dire)
    pct_vs_worst = 100 * (worst_avg - best_avg) / worst_avg if worst_avg > 0 and best_avg > 0 else None

    # 4. Les phrases : l'action d'abord
    best_label = _label(best["start"], best["end"])
    action = f"Programmez vos usages flexibles entre {hm(best['start'])} et {hm(best['end'], True)}"
    headline = f"Meilleur créneau {best_label}"
    if negative:
        headline += " (prix négatifs : le réseau paie pour consommer)"
    if avoid:
        headline += " · à éviter : " + ", ".join(_label(r["start"], r["end"]) for r in avoid)

    def fmt(r):
        return {"start": r["start"].astimezone(PARIS).isoformat(),
                "end": r["end"].astimezone(PARIS).isoformat(),
                "label": _label(r["start"], r["end"]),
                "avg_price": round(r["avg"], 2)}

    return {
        "date": day.isoformat(),
        "action": action,
        "headline": headline,
        "best_window": fmt(best),
        "worst_window": fmt(worst),
        "cheap_ranges": [fmt(r) for r in cheap],
        "avoid_ranges": [fmt(r) for r in avoid],
        "negative_ranges": [fmt(r) for r in negative],
        "stats": {"avg": round(day_avg, 2), "min": round(min(day_prices), 2),
                  "max": round(max(day_prices), 2), "p25": round(p25, 2), "p75": round(p75, 2)},
        "savings": {"load_kwh": load_kwh, "window_hours": n / 4,
                    "vs_worst_eur": round(save_vs_worst, 2),
                    "vs_worst_pct": round(pct_vs_worst) if pct_vs_worst is not None else None,
                    "vs_avg_eur": round(save_vs_avg, 2),
                    "spread_eur_mwh": round(worst_avg - best_avg, 2)},
        "remaining_only": now is not None,
        "slot_count": len(q),
    }


def now_status(advice: dict, now: Optional[datetime] = None) -> dict:
    """Pour aujourd'hui : que faire MAINTENANT ?

    state  : 'go' (consommez), 'wait' (attendez) ou 'avoid' (reportez)
    action : la phrase courte affichée en gros
    detail : une phrase d'explication
    """
    now = (now or datetime.now(PARIS)).astimezone(PARIS)
    best = advice["best_window"]
    b_start, b_end = _iso(best["start"]), _iso(best["end"])
    current = lambda ranges: next((r for r in ranges if _iso(r["start"]) <= now < _iso(r["end"])), None)
    best_txt = f"meilleur créneau {best['label']}"

    # « Avantageux » = nettement sous la moyenne du jour (à mi-chemin entre le 1er quartile et la moyenne)
    st = advice["stats"]
    worth_it = best["avg_price"] <= (st["p25"] + st["avg"]) / 2

    neg = current(advice["negative_ranges"])
    if neg:
        return {"state": "go", "action": f"Consommez maintenant, jusqu'à {hm(_iso(neg['end']), True)}",
                "detail": "Prix négatif : le réseau paie pour consommer."}
    exp = current(advice["avoid_ranges"])
    if exp:
        return {"state": "avoid", "action": f"Reportez vos usages : prix élevé jusqu'à {hm(_iso(exp['end']), True)}",
                "detail": f"Le {best_txt} est plus avantageux." if worth_it
                else "Plus de créneau avantageux aujourd'hui : visez demain."}
    if not worth_it:
        return {"state": "wait", "action": "Pas de créneau avantageux d'ici minuit",
                "detail": "Prix proches de la moyenne : consultez la recommandation de demain."}
    if b_start <= now < b_end:
        return {"state": "go", "action": f"Consommez maintenant, jusqu'à {hm(b_end, True)}",
                "detail": "Vous êtes dans le créneau le moins cher de la journée."}
    cheap = current(advice["cheap_ranges"])
    if cheap:
        return {"state": "go", "action": f"Bon moment pour consommer, jusqu'à {hm(_iso(cheap['end']), True)}",
                "detail": f"Prix bas en ce moment ; le plus bas reste le {best_txt}."}
    return {"state": "wait", "action": f"Attendez {hm(b_start)} pour consommer",
            "detail": f"Prix moyen pour l'instant ; {best_txt}."}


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
    return [Slot(s, e, p) for s, e, p in rows]


def is_complete(day: date, slots: List[Slot]) -> bool:
    """Journée complète ? (92, 96 ou 100 quarts d'heure selon le changement d'heure)."""
    start, end = day_bounds(day)
    expected = int((end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() // 900)
    return len(_to_quarter_hours(slots)) >= expected


def advice_for(day: date, now: Optional[datetime] = None) -> Optional[dict]:
    return build_advice(day, load_slots(day), now=now)
