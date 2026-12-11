from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models


class OrderStatus(models.TextChoices):
    NEW = "new", "Новый"
    ACCEPTED = "accepted", "Принят"
    PREPARING = "preparing", "Готовится"
    READY = "ready", "Готов к подаче"
    SERVED = "served", "Подан"
    COMPLETED = "completed", "Завершён"
    CANCELLED = "cancelled", "Отменён"


class PreparationStatus(models.TextChoices):
    PENDING = "pending", "Ожидает приготовления"
    COOKING = "cooking", "Готовится"
    READY = "ready", "Готово к подаче"
    SERVED = "served", "Подано"
    CANCELLED = "cancelled", "Отменено"


CLOSED_ORDER_STATUSES = (OrderStatus.COMPLETED, OrderStatus.CANCELLED)


class Order(models.Model):
    Status = OrderStatus

    table = models.ForeignKey("reservations.Table", on_delete=models.PROTECT)
    employee = models.ForeignKey(
        "staff.EmployeeProfile", on_delete=models.PROTECT
    )
    shift = models.ForeignKey("shifts.Shift", on_delete=models.PROTECT)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.NEW
    )
    total = models.DecimalField(
        max_digits=28, decimal_places=2, default=Decimal("0.00")
    )
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    sent_to_kitchen_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=OrderStatus.values),
                name="orders_valid_status",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=0),
                name="orders_total_nonnegative",
            ),
        ]

    @property
    def number(self):
        return self.pk

    def __str__(self):
        return f"Заказ №{self.number}"


class OrderItem(models.Model):
    PreparationStatus = PreparationStatus

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    dish = models.ForeignKey("catalog.Dish", on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    comment = models.CharField(max_length=500, blank=True)
    preparation_status = models.CharField(
        max_length=9,
        choices=PreparationStatus.choices,
        default=PreparationStatus.PENDING,
    )
    queued_at = models.DateTimeField(null=True, blank=True)
    cooking_started_at = models.DateTimeField(null=True, blank=True)
    cooking_finished_at = models.DateTimeField(null=True, blank=True)
    served_at = models.DateTimeField(null=True, blank=True)
    line_total = models.GeneratedField(
        expression=models.F("unit_price") * models.F("quantity"),
        output_field=models.DecimalField(max_digits=20, decimal_places=2),
        db_persist=True,
    )

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="orders_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price__gte=0),
                name="orders_item_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    preparation_status__in=PreparationStatus.values
                ),
                name="orders_item_valid_preparation_status",
            ),
        ]

    def __str__(self):
        return f"{self.dish} × {self.quantity}"


class PaymentMethod(models.TextChoices):
    CASH = "cash", "Наличные"
    CARD = "card", "Банковская карта"
    QR = "qr", "QR-перевод"


class PaymentStatus(models.TextChoices):
    PAID = "paid", "Оплачен"


class Payment(models.Model):
    Method = PaymentMethod
    Status = PaymentStatus

    order = models.OneToOneField(
        Order, on_delete=models.PROTECT, related_name="payment"
    )
    amount = models.DecimalField(max_digits=28, decimal_places=2)
    method = models.CharField(max_length=4, choices=Method.choices)
    status = models.CharField(
        max_length=4, choices=Status.choices, default=Status.PAID
    )
    registered_by = models.ForeignKey(
        "staff.EmployeeProfile", on_delete=models.PROTECT,
        related_name="registered_payments",
    )
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="orders_payment_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(method__in=PaymentMethod.values),
                name="orders_payment_valid_method",
            ),
            models.CheckConstraint(
                condition=models.Q(status=PaymentStatus.PAID),
                name="orders_payment_valid_status",
            ),
        ]

    def __str__(self):
        return f"Оплата заказа №{self.order_id}"
