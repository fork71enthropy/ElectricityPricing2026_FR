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