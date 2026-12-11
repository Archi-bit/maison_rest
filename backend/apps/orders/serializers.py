from collections.abc import Mapping

from rest_framework import serializers

from apps.catalog.models import KitchenStation
from apps.orders.models import Order, OrderItem, Payment, PreparationStatus


class OrderItemSerializer(serializers.ModelSerializer):
    dish_id = serializers.IntegerField(read_only=True)
    dish_name = serializers.CharField(source="dish.name", read_only=True)
    line_total = serializers.DecimalField(
        max_digits=20, decimal_places=2, read_only=True
    )

    class Meta:
        model = OrderItem
        fields = (
            "id", "dish_id", "dish_name", "quantity", "unit_price",
            "line_total", "comment",
        )
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    number = serializers.IntegerField(read_only=True)
    table_id = serializers.IntegerField(read_only=True)
    employee_id = serializers.IntegerField(read_only=True)
    shift_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Order
        fields = (
            "id", "number", "table_id", "employee_id", "shift_id", "status",
            "total", "comment", "created_at", "updated_at", "completed_at",
        )
        read_only_fields = fields


class OrderDetailItemSerializer(OrderItemSerializer):
    class Meta(OrderItemSerializer.Meta):
        fields = (
            *OrderItemSerializer.Meta.fields, "preparation_status",
            "queued_at", "cooking_started_at", "cooking_finished_at",
        )
        read_only_fields = fields


class OrderDetailSerializer(OrderSerializer):
    items = OrderDetailItemSerializer(many=True, read_only=True)

    class Meta(OrderSerializer.Meta):
        fields = (*OrderSerializer.Meta.fields, "sent_to_kitchen_at", "items")
        read_only_fields = fields


class OrderFiltersSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=Order.Status.choices, required=False
    )
    table_id = serializers.IntegerField(min_value=1, required=False)
    employee_id = serializers.IntegerField(min_value=1, required=False)
    search = serializers.IntegerField(
        source="pk", min_value=1, required=False,
        help_text="Точный номер заказа.",
    )


class OrderWriteSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra_fields = data.keys() - self.fields.keys()
            if extra_fields:
                raise serializers.ValidationError({
                    field: "Это поле нельзя передавать."
                    for field in sorted(extra_fields)
                })
        return super().to_internal_value(data)


class CreateOrderSerializer(OrderWriteSerializer):
    table_id = serializers.IntegerField(min_value=1)
    comment = serializers.CharField(
        max_length=500, allow_blank=True, default=""
    )


class EditOrderSerializer(OrderWriteSerializer):
    comment = serializers.CharField(max_length=500, allow_blank=True)


class EditOrderItemSerializer(OrderWriteSerializer):
    quantity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)


class AddOrderItemSerializer(EditOrderItemSerializer):
    dish_id = serializers.IntegerField(min_value=1)
    comment = serializers.CharField(
        max_length=500, allow_blank=True, default=""
    )


class OrderErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class RegisterPaymentSerializer(OrderWriteSerializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)


class PaymentSerializer(serializers.ModelSerializer):
    order_id = serializers.IntegerField(read_only=True)
    registered_by_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id", "order_id", "amount", "method", "status",
            "registered_by_id", "paid_at",
        )
        read_only_fields = fields


class OrderPaymentStatusSerializer(serializers.Serializer):
    order_id = serializers.IntegerField(read_only=True)
    status = serializers.ChoiceField(
        choices=[("unpaid", "Не оплачен"), *Payment.Status.choices],
        read_only=True,
    )


class KitchenItemSerializer(serializers.ModelSerializer):
    order_number = serializers.IntegerField(source="order_id", read_only=True)
    table_number = serializers.IntegerField(
        source="order.table.number", read_only=True
    )
    dish_name = serializers.CharField(source="dish.name", read_only=True)
    station = serializers.ChoiceField(
        source="dish.kitchen_station",
        choices=KitchenStation.choices,
        read_only=True,
    )

    class Meta:
        model = OrderItem
        fields = (
            "id", "order_number", "table_number", "dish_name", "quantity",
            "comment", "station", "preparation_status", "queued_at",
            "cooking_started_at", "cooking_finished_at",
        )
        read_only_fields = fields


class ServedItemSerializer(KitchenItemSerializer):
    class Meta(KitchenItemSerializer.Meta):
        fields = (*KitchenItemSerializer.Meta.fields, "served_at")
        read_only_fields = fields


class KitchenQueueFiltersSerializer(serializers.Serializer):
    station = serializers.ChoiceField(
        source="dish__kitchen_station",
        choices=KitchenStation.choices,
        required=False,
    )
    status = serializers.ChoiceField(
        source="preparation_status",
        choices=PreparationStatus.choices,
        required=False,
    )
