from django.core.validators import MinValueValidator
from django.db import models


class Table(models.Model):
    number = models.PositiveIntegerField(
        unique=True, validators=[MinValueValidator(1)]
    )
    capacity = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )

    def __str__(self):
        return f"Стол №{self.number}"


class ReservationStatus(models.TextChoices):
    PENDING = "pending", "Ожидает подтверждения"
    CONFIRMED = "confirmed", "Подтверждено"
    SEATED = "seated", "Гости заняли стол"
    COMPLETED = "completed", "Завершено"
    CANCELLED = "cancelled", "Отменено"


class Reservation(models.Model):
    Status = ReservationStatus

    table = models.ForeignKey(
        Table, on_delete=models.PROTECT, related_name="reservations"
    )
    guest_name = models.CharField(max_length=120)
    party_size = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(
        max_length=9, choices=Status.choices, default=Status.PENDING
    )
    shift = models.ForeignKey(
        "shifts.Shift", on_delete=models.PROTECT, related_name="reservations",
        null=True, blank=True,
    )

    class Meta:
        ordering = ("starts_at", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")),
                name="reservations_valid_times",
            ),
            models.CheckConstraint(
                condition=models.Q(party_size__gte=1),
                name="reservations_positive_party_size",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status__in=(
                            ReservationStatus.PENDING, ReservationStatus.CONFIRMED,
                        ),
                        shift__isnull=True,
                    )
                    | models.Q(
                        status__in=(
                            ReservationStatus.SEATED, ReservationStatus.COMPLETED,
                        ),
                        shift__isnull=False,
                    )
                    | models.Q(status=ReservationStatus.CANCELLED)
                ),
                name="reservations_valid_status_and_shift",
            ),
            models.UniqueConstraint(
                fields=["table"],
                condition=models.Q(status=ReservationStatus.SEATED),
                name="reservations_one_seated_party",
            ),
        ]

    def __str__(self):
        return f"Бронирование №{self.pk}"
