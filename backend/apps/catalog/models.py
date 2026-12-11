from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


class KitchenStation(models.TextChoices):
    HOT = "hot", "Горячий цех"
    COLD = "cold", "Холодный цех"
    BAR = "bar", "Бар"
    DESSERTS = "desserts", "Десерты"


class Category(models.Model):
    name = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return self.name


class Dish(models.Model):
    name = models.CharField(max_length=255)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_available = models.BooleanField(default=True)
    kitchen_station = models.CharField(
        max_length=8,
        choices=KitchenStation.choices,
        default=KitchenStation.HOT,
    )
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dishes",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gte=0),
                name="catalog_dish_price_nonnegative",
            ),
        ]

    def __str__(self):
        return self.name
