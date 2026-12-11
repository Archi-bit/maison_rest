from typing import Literal

from rest_framework import serializers

from apps.orders.models import PreparationStatus
from apps.orders.serializers import OrderDetailSerializer
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.serializers import EmployeeProfileSerializer


class ShiftSerializer(serializers.ModelSerializer):
    opened_by_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Shift
        fields = ("id", "opened_at", "closed_at", "opened_by_id", "status")
        read_only_fields = fields


class ClosedShiftSerializer(ShiftSerializer):
    closed_by_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta(ShiftSerializer.Meta):
        fields = (*ShiftSerializer.Meta.fields, "closed_by_id")
        read_only_fields = fields


class CloseShiftSerializer(serializers.Serializer):
    shift_id = serializers.IntegerField(
        min_value=1, help_text="ID текущей смены, которую нужно закрыть."
    )


class ShiftEmployeeSerializer(serializers.ModelSerializer):
    shift_id = serializers.IntegerField(read_only=True)
    employee = EmployeeProfileSerializer(read_only=True)

    class Meta:
        model = ShiftEmployee
        fields = ("id", "shift_id", "employee", "added_at")
        read_only_fields = fields


class TableAssignmentSerializer(serializers.ModelSerializer):
    shift_id = serializers.IntegerField(read_only=True)
    table_id = serializers.IntegerField(read_only=True)
    table_number = serializers.IntegerField(
        source="table.number", read_only=True
    )
    waiter = EmployeeProfileSerializer(read_only=True)

    class Meta:
        model = TableAssignment
        fields = (
            "id", "shift_id", "table_id", "table_number", "waiter", "assigned_at",
        )
        read_only_fields = fields


class ServiceTableSerializer(TableAssignmentSerializer):
    capacity = serializers.IntegerField(
        source="table.capacity", allow_null=True, read_only=True
    )
    status = serializers.SerializerMethodField()
    active_orders = OrderDetailSerializer(
        source="table.active_orders", many=True, read_only=True
    )
    ready_item_count = serializers.SerializerMethodField()

    class Meta(TableAssignmentSerializer.Meta):
        fields = (
            *TableAssignmentSerializer.Meta.fields, "capacity", "status",
            "active_orders", "ready_item_count",
        )
        read_only_fields = fields

    def get_status(self, assignment) -> Literal["assigned", "occupied"]:
        if assignment.has_seated_reservation or assignment.table.active_orders:
            return "occupied"
        return "assigned"

    def get_ready_item_count(self, assignment) -> int:
        return sum(
            item.preparation_status == PreparationStatus.READY
            for order in assignment.table.active_orders
            for item in order.items.all()
        )


class WaiterWorkloadSerializer(serializers.Serializer):
    waiter = EmployeeProfileSerializer(source="*", read_only=True)
    active_table_count = serializers.IntegerField(read_only=True)


class AddShiftEmployeeSerializer(serializers.Serializer):
    employee_id = serializers.IntegerField(
        min_value=1, help_text="ID профиля активного сотрудника."
    )


class ReassignTableSerializer(serializers.Serializer):
    waiter_id = serializers.IntegerField(
        min_value=1, help_text="ID профиля официанта из текущей смены."
    )


class AutoAssignTableSerializer(serializers.Serializer):
    table_id = serializers.IntegerField(min_value=1, help_text="ID стола.")


class AssignTableSerializer(AutoAssignTableSerializer, ReassignTableSerializer):
    pass
