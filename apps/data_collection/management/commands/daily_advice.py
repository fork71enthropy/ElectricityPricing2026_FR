"""python3 manage.py daily_advice  -> calcule et envoie la recommandation de demain.

Options :
  --date AAAA-MM-JJ   un autre jour (défaut : demain, heure de Paris)
  --dry-run           affiche le message sans rien enregistrer ni envoyer
  --force             renvoie même si le message de ce jour est déjà parti
"""
import os
from datetime import date, datetime, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.data_collection.advisor import PARIS, build_advice, is_complete, load_slots
from apps.data_collection.models import DailyAdvice
from apps.data_collection.notify import format_message, send_telegram, telegram_configured


class Command(BaseCommand):
    help = "Calcule la recommandation du jour (créneaux à privilégier / à éviter) et l'envoie sur Telegram."

    def add_arguments(self, parser):
        parser.add_argument("--date", type=date.fromisoformat, help="Jour visé, AAAA-MM-JJ (défaut : demain)")
        parser.add_argument("--dry-run", action="store_true", help="Afficher sans enregistrer ni envoyer")
        parser.add_argument("--force", action="store_true", help="Renvoyer même si déjà envoyé")

    def handle(self, *args, **options):
        day = options["date"] or (datetime.now(PARIS).date() + timedelta(days=1))

        slots = load_slots(day)
        if not is_complete(day, slots):
            # Prix pas encore publiés (ou collecte ratée) : on n'envoie pas une demi-journée.
            # CommandError -> code de sortie 1 -> le cron apparaît en échec dans Railway.
            raise CommandError(f"Prix incomplets pour {day} ({len(slots)} créneaux en base) : "
                               "lance d'abord collect_prices.")

        advice = build_advice(day, slots)
        message = format_message(advice, os.getenv("SITE_URL", ""))

        if options["dry_run"]:
            self.stdout.write(message)
            return

        obj, _ = DailyAdvice.objects.update_or_create(
            bidding_zone="FR", day=day, defaults={"payload": advice})

        if obj.notified_at and not options["force"]:
            self.stdout.write(f"Déjà envoyé le {timezone.localtime(obj.notified_at, PARIS):%d/%m à %H:%M} : rien à faire (--force pour renvoyer).")
            return
        if not telegram_configured():
            self.stdout.write(self.style.WARNING("Telegram non configuré : recommandation enregistrée, pas envoyée.\n"))
            self.stdout.write(message)
            return
        try:
            send_telegram(message)
        except Exception as exc:
            raise CommandError(f"Échec de l'envoi : {exc}") from exc

        obj.notified_at, obj.notify_channel = timezone.now(), "telegram"
        obj.save(update_fields=["notified_at", "notify_channel", "updated_at"])
        self.stdout.write(self.style.SUCCESS(f"Recommandation du {day} envoyée : {advice['headline']}"))
