from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError

from apps.data_collection.eco2mix import collect_eco2mix


class Command(BaseCommand):
    help = "Collecte la consommation et la production RTE (éCO2mix) et les enregistre en base."

    def add_arguments(self, parser):
        parser.add_argument("--start", type=date.fromisoformat,
                            help="Premier jour inclus, AAAA-MM-JJ (défaut : aujourd'hui)")
        parser.add_argument("--end", type=date.fromisoformat,
                            help="Dernier jour EXCLU, AAAA-MM-JJ (défaut : start + 1 jour)")

    def handle(self, *args, **options):
        start = options["start"] or date.today()
        end = options["end"] or start + timedelta(days=1)
        try:
            saved = collect_eco2mix(start, end)
        except Exception as exc:
            raise CommandError(f"Échec de la collecte éCO2mix : {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"éCO2mix : {saved} points enregistrés ({start} -> {end})"))
