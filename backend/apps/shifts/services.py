from django.core.exceptions import ValidationError
from django.db import transaction

from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class ShiftConflict(Exception):
    pass


def open_shift(opened_by):
    shift, created = Shift.objects.get_or_create(
        status=Shift.Status.OPEN, defaults={"opened_by": opened_by}
    )
    if not created:
        raise ShiftConflict("Рабочая смена уже открыта.")
    return shift


def get_current_shift(*, lock=False):
    shifts = Shift.objects.all()
    if lock:
        shifts = shifts.select_for_update()
    return shifts.get(status=Shift.Status.OPEN)


def _get_active_employee(employee_id, roles):
    # Блокируем профиль и учётную запись на время проверки и записи.
    return (
        EmployeeProfile.objects.select_related("user")
        .select_for_update()
        .filter(pk=employee_id, user__is_active=True, role__in=roles)
        .first()
    )


@transaction.atomic
def add_shift_employee(employee_id):
    shift = get_current_shift(lock=True)
    employee = _get_active_employee(employee_id, EmployeeProfile.Role.values)
    if employee is None:
        raise ValidationError({"employee_id": "Укажите активного сотрудника."})

    participant, created = ShiftEmployee.objects.get_or_create(
        shift=shift, employee=employee
    )
    if not created:
        raise ShiftConflict("Сотрудник уже добавлен в текущую смену.")
    return participant


@transaction.atomic
def assign_table(table_id, waiter_id):
    shift = get_current_shift(lock=True)
    table = Table.objects.select_for_update().filter(pk=table_id).first()
    if table is None:
        raise ValidationError({"table_id": "Стол не найден."})

    waiter = _get_active_employee(waiter_id, (EmployeeProfile.Role.WAITER,))
    if waiter is None:
        raise ValidationError({"waiter_id": "Укажите активного официанта."})
    if not shift.employees.filter(employee=waiter).exists():
        raise ValidationError(
            {"waiter_id": "Официант должен участвовать в текущей смене."}
        )

    assignment, created = TableAssignment.objects.get_or_create(
        shift=shift, table=table, defaults={"waiter": waiter}
    )
    if not created:
        raise ShiftConflict("У стола уже есть ответственный официант.")
    return assignment
