"""Envoi de la recommandation sur Telegram.

Pourquoi Telegram : gratuit, notification push instantanée sur le téléphone,
une seule requête HTTP POST, et pas de serveur mail à configurer.

Mise en place (5 min) :
1. Dans Telegram, écrire à @BotFather -> /newbot -> récupérer le TOKEN.
2. Écrire n'importe quel message à ton nouveau bot.
3. Ouvrir https://api.telegram.org/bot<TOKEN>/getUpdates -> lire "chat":{"id": ...}.
4. Mettre TELEGRAM_BOT_TOKEN et TELEGRAM_CHAT_ID dans .env (et dans Railway > Variables).
"""
import logging
import os

import requests

logger = logging.getLogger(__name__)

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]


def fr(x: float, decimals: int = 2) -> str:
    """Nombre au format français : 1234.5 -> '1 234,50'."""
    return f"{x:,.{decimals}f}".replace(",", "\u202f").replace(".", ",")


def format_message(advice: dict, site_url: str = "") -> str:
    """Le texte du message : court, lisible sur un écran verrouillé."""
    from datetime import date
    d = date.fromisoformat(advice["date"])
    best, s = advice["best_window"], advice["savings"]
    lines = [
        f"⚡ {JOURS[d.weekday()].capitalize()} {d.day} {MOIS[d.month - 1]}",
        f"{advice['action']}.",
        "",
        f"✅ Meilleur créneau : {best['label']} ({fr(best['avg_price'], 0)} €/MWh)",
    ]
    for r in advice["negative_ranges"]:
        lines.append(f"💸 Prix négatif {r['label']} : le réseau paie pour consommer")
    if advice["avoid_ranges"]:
        lines.append("⛔ À éviter : " + ", ".join(r["label"] for r in advice["avoid_ranges"]))
    saving = f"💶 Économie estimée : {fr(s['vs_worst_eur'])} € pour {fr(s['load_kwh'], 0)} kWh"
    if s.get("vs_worst_pct") is not None:
        saving += f" (−{s['vs_worst_pct']} % par rapport au pire créneau)"
    lines += ["", saving]
    if site_url:
        lines += ["", site_url]
    return "\n".join(lines)


def telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def send_telegram(text: str) -> None:
    """POST vers l'API Bot de Telegram. Lève une exception si l'envoi échoue."""
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        raise RuntimeError("TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID manquant")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=15,
    )
    if not response.ok:
        # on ne logue jamais l'URL : elle contient le token
        raise RuntimeError(f"Telegram a répondu {response.status_code} : {response.text[:200]}")
    logger.info("Recommandation envoyée sur Telegram (chat %s)", chat_id)
