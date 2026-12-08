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


def format_message(advice: dict, site_url: str = "") -> str:
    """Le texte du message : court, lisible sur un écran verrouillé."""
    from datetime import date
    d = date.fromisoformat(advice["date"])
    best, s = advice["best_window"], advice["savings"]
    lines = [
        f"⚡ Action pour {JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}",
        "",
        f"✅ Consomme entre {best['label']} ({best['avg_price']:.0f} €/MWh en moyenne)",
    ]
    for r in advice["negative_ranges"]:
        lines.append(f"💸 Prix négatif {r['label']} : le réseau paie pour consommer")
    if advice["avoid_ranges"]:
        lines.append("⛔ Évite " + ", ".join(r["label"] for r in advice["avoid_ranges"]))
    lines += [
        "",
        f"💶 Économie estimée : {s['vs_worst_eur']:.2f} € pour {s['load_kwh']:g} kWh "
        f"placés au meilleur moment plutôt qu'au pire "
        f"({s['vs_avg_eur']:.2f} € par rapport à la moyenne du jour).",
    ]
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
