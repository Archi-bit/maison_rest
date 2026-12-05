from django.core.validators import MinValueValidator
from django.db import models


class Table(models.Model):
    number = models.PositiveIntegerField(
        unique=True, validators=[MinValueValidator(1)]
    )

    def __str__(self):
        return f"Стол №{self.number}"
