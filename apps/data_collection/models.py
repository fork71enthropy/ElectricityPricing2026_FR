from django.db import models


class SpotPrice(models.Model):
    """Un prix day-ahead pour une zone et un créneau donnés."""

    class Resolution(models.TextChoices):
        PT15M = "PT15M", "15 minutes"
        PT60M = "PT60M", "60 minutes"

    bidding_zone = models.CharField(max_length=16, default="FR")
    start_date = models.DateTimeField()
    end_date = models.DateTimeField()
    resolution = models.CharField(
        max_length=5, choices=Resolution.choices, default=Resolution.PT15M
    )
    price_eur_mwh = models.FloatField()
    source = models.CharField(max_length=32, default="entsoe")
    ingested_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["bidding_zone", "start_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["bidding_zone", "start_date"],
                name="uniq_spotprice_zone_start",
            )
        ]

    def __str__(self):
        return f"{self.bidding_zone} {self.start_date} ({self.resolution}) : {self.price_eur_mwh} €/MWh"


class GenerationMix(models.Model):
    """Consommation et production par filière (RTE éCO2mix), un point par quart d'heure."""

    bidding_zone = models.CharField(max_length=16, default="FR")
    timestamp = models.DateTimeField()                      # début du quart d'heure (UTC en base)
    consumption_mw = models.FloatField(null=True)           # consommation réalisée
    forecast_mw = models.FloatField(null=True)              # prévision RTE du jour J
    nuclear_mw = models.FloatField(null=True)
    wind_mw = models.FloatField(null=True)
    solar_mw = models.FloatField(null=True)
    hydro_mw = models.FloatField(null=True)
    gas_mw = models.FloatField(null=True)
    coal_mw = models.FloatField(null=True)
    oil_mw = models.FloatField(null=True)
    bioenergy_mw = models.FloatField(null=True)
    co2_g_per_kwh = models.FloatField(null=True)
    source = models.CharField(max_length=32, default="rte_eco2mix")
    ingested_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["bidding_zone", "timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=["bidding_zone", "timestamp"],
                name="uniq_generationmix_zone_ts",
            )
        ]

    def __str__(self):
        return f"{self.bidding_zone} {self.timestamp} : {self.consumption_mw} MW"


class DailyAdvice(models.Model):
    """La recommandation calculée pour un jour, et la trace de son envoi."""

    bidding_zone = models.CharField(max_length=16, default="FR")
    day = models.DateField()
    payload = models.JSONField()                       # le dict renvoyé par advisor.build_advice
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notified_at = models.DateTimeField(null=True, blank=True)
    notify_channel = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["-day"]
        constraints = [
            models.UniqueConstraint(fields=["bidding_zone", "day"], name="uniq_dailyadvice_zone_day")
        ]

    def __str__(self):
        return f"{self.bidding_zone} {self.day} : {self.payload.get('headline', '')}"