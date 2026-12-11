from datetime import date, timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.orders.models import Payment


PERIOD_DAYS = {"today": 1, "7d": 7, "30d": 30}


class PeriodFiltersSerializer(serializers.Serializer):
    period = serializers.ChoiceField(
        choices=tuple(PERIOD_DAYS),
        required=False,
        help_text="Календарные дни, включая сегодня. По умолчанию today.",
    )
    date_from = serializers.DateField(required=False, help_text="Первый день.")
    date_to = serializers.DateField(
        required=False, help_text="Последний день включительно."
    )
    shift_id = serializers.IntegerField(
        min_value=1,
        required=False,
        help_text="ID смены. Без дат и period охватывает всю смену.",
    )

    def validate(self, attrs):
        period = attrs.pop("period", None)
        date_from = attrs.get("date_from")
        date_to = attrs.get("date_to")
        if date_from is not None or date_to is not None:
            if period is not None:
                raise serializers.ValidationError({
                    "period": "Укажите либо период, либо диапазон дат."
                })
            if date_from is None or date_to is None:
                missing = "date_from" if date_from is None else "date_to"
                raise serializers.ValidationError({
                    missing: "Укажите обе даты."
                })
            if date_to < date_from:
                raise serializers.ValidationError({
                    "date_to": "Дата окончания должна быть не раньше начала."
                })
        elif period is not None or "shift_id" not in attrs:
            date_to = timezone.localdate()
            days = PERIOD_DAYS[period or "today"]
            date_from = date_to - timedelta(days=days - 1)
        return {**attrs, "date_from": date_from, "date_to": date_to}


class DishFiltersSerializer(PeriodFiltersSerializer):
    sort = serializers.ChoiceField(
        choices=("quantity", "revenue"),
        default="quantity",
        help_text="Сортировка по убыванию количества или выручки.",
    )
    limit = serializers.IntegerField(min_value=1, max_value=100, default=10)


class CompareFiltersSerializer(PeriodFiltersSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        date_from = attrs["date_from"]
        date_to = attrs["date_to"]
        if date_from is None:
            raise serializers.ValidationError({
                "period": "Для сравнения укажите период или диапазон дат."
            })
        if (date_from - date.min).days <= (date_to - date_from).days:
            raise serializers.ValidationError({
                "date_from": "Предыдущий период выходит за границы календаря."
            })
        return attrs


class MoneyField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(max_digits=48, decimal_places=2, **kwargs)


class PercentField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(max_digits=52, decimal_places=2, **kwargs)


class SummarySerializer(serializers.Serializer):
    revenue = MoneyField(help_text="Сумма успешных оплат за период.")
    created_orders = serializers.IntegerField(
        help_text="Заказы, созданные за период."
    )
    paid_orders = serializers.IntegerField(
        help_text="Заказы с успешной оплатой за период."
    )
    completed_orders = serializers.IntegerField(
        help_text="Завершённые среди созданных за период заказов."
    )
    cancelled_orders = serializers.IntegerField(
        help_text="Отменённые среди созданных за период заказов."
    )
    average_check = MoneyField(
        help_text="Выручка, делённая на число оплаченных заказов."
    )
    dishes_sold = serializers.IntegerField(
        help_text="Единицы блюд в оплаченных заказах без отменённых позиций."
    )


class PopularDishSerializer(serializers.Serializer):
    dish_id = serializers.IntegerField()
    name = serializers.CharField()
    category = serializers.CharField(
        allow_null=True, help_text="Текущая категория блюда, если она указана."
    )
    quantity_sold = serializers.IntegerField()
    revenue = MoneyField(
        help_text="Сумма стоимостей позиций по сохранённым ценам."
    )


class PaymentMethodStatisticsSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    method_name = serializers.CharField()
    payment_count = serializers.IntegerField()
    amount = MoneyField()
    revenue_percent = PercentField(help_text="Доля от выручки в процентах.")


class ShiftStatisticsSerializer(serializers.Serializer):
    shift_id = serializers.IntegerField()
    opened_at = serializers.DateTimeField()
    closed_at = serializers.DateTimeField(allow_null=True)
    order_count = serializers.IntegerField()
    paid_orders = serializers.IntegerField()
    revenue = MoneyField()
    average_check = MoneyField()


class WaiterStatisticsSerializer(serializers.Serializer):
    waiter_id = serializers.IntegerField()
    first_name = serializers.CharField(allow_blank=True)
    last_name = serializers.CharField(allow_blank=True)
    served_orders = serializers.IntegerField(
        help_text="Неотменённые заказы сотрудника, созданные за период."
    )
    completed_orders = serializers.IntegerField()
    revenue = MoneyField()
    average_check = MoneyField()


class DateRangeSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()


class MoneyComparisonSerializer(serializers.Serializer):
    current = MoneyField()
    previous = MoneyField()
    difference = MoneyField()
    percent_change = PercentField(allow_null=True)


class CountComparisonSerializer(serializers.Serializer):
    current = serializers.IntegerField()
    previous = serializers.IntegerField()
    difference = serializers.IntegerField()
    percent_change = PercentField(allow_null=True)


class PeriodComparisonSerializer(serializers.Serializer):
    current_period = DateRangeSerializer()
    previous_period = DateRangeSerializer()
    revenue = MoneyComparisonSerializer()
    paid_orders = CountComparisonSerializer()
    average_check = MoneyComparisonSerializer()


class AnalyticsErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
