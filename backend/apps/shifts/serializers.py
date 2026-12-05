from rest_framework import serializers

from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.serializers import EmployeeProfileSerializer


class ShiftSerializer(serializers.ModelSerializer):
    opened_by_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Shift
        fields = ("id", "opened_at", "closed_at", "opened_by_id", "status")
        read_only_fields = fields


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


class AddShiftEmployeeSerializer(serializers.Serializer):
    employee_id = serializers.IntegerField(
        min_value=1, help_text="ID профиля активного сотрудника."
    )


class AssignTableSerializer(serializers.Serializer):
    table_id = serializers.IntegerField(min_value=1, help_text="ID стола.")
    waiter_id = serializers.IntegerField(
        min_value=1, help_text="ID профиля официанта из текущей смены."
    )
