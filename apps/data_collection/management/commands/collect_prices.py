from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.data_collection.collect import collect, collect_day_ahead


class Command(BaseCommand):
    help = "Collecte les prix day-ahead ENTSO-E (FR) et les enregistre en base."

    def add_arguments(self, parser):
        parser.add_argument("--start", type=date.fromisoformat,
                            help="Premier jour inclus, AAAA-MM-JJ (backfill)")
        parser.add_argument("--end", type=date.fromisoformat,
                            help="Dernier jour EXCLU, AAAA-MM-JJ (défaut : aujourd'hui)")

    def handle(self, *args, **options):
        start, end = options["start"], options["end"]
        try:
            if start:
                saved = collect(start, end or date.today())
            else:
                saved = collect_day_ahead()
        except Exception as exc:
            raise CommandError(f"Échec de la collecte : {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Collecte terminée : {saved} créneaux enregistrés"))
