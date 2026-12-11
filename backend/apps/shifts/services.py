from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.orders.models import CLOSED_ORDER_STATUSES, Order
from apps.reservations.models import Reservation, Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


MANAGER_ROLES = (EmployeeProfile.Role.OWNER, EmployeeProfile.Role.ADMIN)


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


@transaction.atomic
def close_shift(shift_id, closed_by):
    if closed_by.role not in MANAGER_ROLES:
        raise PermissionDenied("Закрывать смену могут владелец и администратор.")

    shift = Shift.objects.select_for_update().get(pk=shift_id)
    if shift.status != Shift.Status.OPEN:
        raise ShiftConflict("Рабочая смена уже закрыта.")

    active_orders = Order.objects.filter(shift=shift).exclude(
        status__in=CLOSED_ORDER_STATUSES
    )
    if active_orders.filter(payment__isnull=True).exists():
        raise ShiftConflict("В смене есть неоплаченные действующие заказы.")
    if active_orders.exists():
        raise ShiftConflict(
            "В смене есть незавершённые заказы и обслуживание столов."
        )
    if shift.reservations.filter(status=Reservation.Status.SEATED).exists():
        raise ShiftConflict("В смене есть занятые столы по бронированиям.")

    shift.closed_at = timezone.now()
    shift.closed_by = closed_by
    shift.status = Shift.Status.CLOSED
    shift.save(update_fields=["status", "closed_by", "closed_at"])
    shift.table_assignments.filter(ended_at__isnull=True).update(
        ended_at=shift.closed_at
    )
    return shift


def _get_active_employee(employee_id, roles):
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


def _get_shift_waiter(shift, waiter_id):
    waiter = _get_active_employee(waiter_id, (EmployeeProfile.Role.WAITER,))
    if waiter is None:
        raise ValidationError({"waiter_id": "Укажите активного официанта."})
    if not shift.employees.filter(employee=waiter).exists():
        raise ValidationError(
            {"waiter_id": "Официант должен участвовать в текущей смене."}
        )
    return waiter


def waiter_workload(shift):
    return (
        EmployeeProfile.objects.filter(
            pk__in=shift.employees.values("employee_id"),
            role=EmployeeProfile.Role.WAITER,
            user__is_active=True,
        )
        .select_related("user")
        .annotate(active_table_count=Count(
            "tableassignment",
            filter=Q(
                tableassignment__shift=shift,
                tableassignment__ended_at__isnull=True,
            ),
        ))
        .order_by("active_table_count", "pk")
    )


def _least_loaded_waiter(shift):
    waiter_ids = waiter_workload(shift).values_list("pk", flat=True)
    for waiter_id in waiter_ids:
        waiter = _get_active_employee(waiter_id, (EmployeeProfile.Role.WAITER,))
        if waiter is not None:
            return waiter
    raise ShiftConflict("В текущей смене нет активных официантов.")


@transaction.atomic
def assign_table(table_id, waiter_id=None):
    shift = get_current_shift(lock=True)
    table = Table.objects.select_for_update().filter(pk=table_id).first()
    if table is None:
        raise ValidationError({"table_id": "Стол не найден."})
    if shift.table_assignments.filter(table=table, ended_at__isnull=True).exists():
        raise ShiftConflict("У стола уже есть ответственный официант.")

    if waiter_id is None:
        waiter = _least_loaded_waiter(shift)
    else:
        waiter = _get_shift_waiter(shift, waiter_id)
    return TableAssignment.objects.create(shift=shift, table=table, waiter=waiter)


@transaction.atomic
def reassign_table(table_id, waiter_id):
    shift = get_current_shift(lock=True)
    assignment = shift.table_assignments.select_related("table").get(
        table_id=table_id, ended_at__isnull=True,
    )
    waiter = _get_shift_waiter(shift, waiter_id)
    if assignment.waiter_id == waiter.pk:
        raise ShiftConflict("Стол уже закреплён за этим официантом.")

    assignment.waiter = waiter
    assignment.save(update_fields=["waiter"])
    Order.objects.filter(shift=shift, table_id=table_id).exclude(
        status__in=CLOSED_ORDER_STATUSES
    ).update(employee=waiter, updated_at=timezone.now())
    return assignment
