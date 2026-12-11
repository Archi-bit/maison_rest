from django.db import models
from django.utils import timezone


class Shift(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Открыта"
        CLOSED = "closed", "Закрыта"

    opened_at = models.DateTimeField(default=timezone.now, editable=False)
    closed_at = models.DateTimeField(null=True, blank=True)
    opened_by = models.ForeignKey(
        "staff.EmployeeProfile",
        on_delete=models.PROTECT,
        related_name="opened_shifts",
    )
    closed_by = models.ForeignKey(
        "staff.EmployeeProfile", on_delete=models.PROTECT,
        related_name="closed_shifts", null=True, blank=True,
    )
    status = models.CharField(
        max_length=6, choices=Status.choices, default=Status.OPEN
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["status"],
                condition=models.Q(status="open"),
                name="shifts_one_open_shift",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="open", closed_at__isnull=True)
                    | (
                        models.Q(
                            status="closed", closed_at__gte=models.F("opened_at")
                        )
                        & models.Q(closed_at__isnull=False)
                    )
                ),
                name="shifts_valid_status_and_times",
            ),
        ]

    def __str__(self):
        return f"Смена №{self.pk}"


class ShiftEmployee(models.Model):
    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, related_name="employees"
    )
    employee = models.ForeignKey(
        "staff.EmployeeProfile", on_delete=models.PROTECT
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["shift", "employee"], name="shifts_unique_employee"
            ),
        ]

    def __str__(self):
        return f"{self.shift} — {self.employee}"


class TableAssignment(models.Model):
    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, related_name="table_assignments"
    )
    table = models.ForeignKey("reservations.Table", on_delete=models.PROTECT)
    waiter = models.ForeignKey(
        "staff.EmployeeProfile", on_delete=models.PROTECT
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["shift", "table"],
                condition=models.Q(ended_at__isnull=True),
                name="shifts_unique_active_table_assignment",
            ),
        ]

    def __str__(self):
        return f"{self.shift} — {self.table}"
