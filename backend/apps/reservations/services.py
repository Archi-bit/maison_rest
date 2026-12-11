from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.orders.models import CLOSED_ORDER_STATUSES, Order
from apps.reservations.models import Reservation, Table
from apps.shifts.models import Shift
from apps.shifts.services import ShiftConflict, assign_table, get_current_shift
from apps.staff.models import EmployeeProfile


class ReservationConflict(Exception):
    pass


def _fits_table(table, party_size):
    return table.capacity is None or party_size <= table.capacity


def _check_availability(table, starts_at, ends_at):
    if table.reservations.filter(
        status__in=(Reservation.Status.CONFIRMED, Reservation.Status.SEATED),
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).exists():
        raise ReservationConflict("Стол уже забронирован на это время.")


def _lock_reservation(reservation_id):
    # Создание и подтверждение проверяют интервалы под одной блокировкой стола.
    table_id = Reservation.objects.values_list("table_id", flat=True).get(
        pk=reservation_id
    )
    table = Table.objects.select_for_update().get(pk=table_id)
    reservation = table.reservations.select_for_update().get(pk=reservation_id)
    return reservation, table


def _has_active_orders(table):
    return Order.objects.filter(
        shift__status=Shift.Status.OPEN, table=table,
    ).exclude(status__in=CLOSED_ORDER_STATUSES).exists()


@transaction.atomic
def request_reservation(table_id, guest_name, party_size, starts_at, ends_at):
    table = Table.objects.select_for_update().filter(pk=table_id).first()
    if table is None:
        raise ValidationError({"table_id": "Стол не найден."})
    if starts_at <= timezone.now():
        raise ValidationError({"starts_at": "Укажите время в будущем."})
    if ends_at <= starts_at:
        raise ValidationError({
            "ends_at": "Окончание должно быть позже начала.",
        })
    if not _fits_table(table, party_size):
        raise ValidationError({"party_size": "Превышена вместимость стола."})

    _check_availability(table, starts_at, ends_at)
    return Reservation.objects.create(
        table=table, guest_name=guest_name, party_size=party_size,
        starts_at=starts_at, ends_at=ends_at,
    )


@transaction.atomic
def confirm_reservation(reservation_id):
    reservation, table = _lock_reservation(reservation_id)
    if reservation.status != Reservation.Status.PENDING:
        raise ReservationConflict("Подтвердить можно только ожидающую заявку.")
    now = timezone.now()
    if reservation.ends_at <= now:
        raise ReservationConflict("Время бронирования истекло.")
    if not _fits_table(table, reservation.party_size):
        raise ReservationConflict("Превышена вместимость стола.")

    _check_availability(table, reservation.starts_at, reservation.ends_at)
    if reservation.starts_at <= now and _has_active_orders(table):
        raise ReservationConflict("На столе ещё есть действующие заказы.")
    reservation.status = Reservation.Status.CONFIRMED
    reservation.save(update_fields=["status"])
    return reservation


@transaction.atomic
def seat_reservation(reservation_id):
    shift = get_current_shift(lock=True)
    reservation, table = _lock_reservation(reservation_id)
    if reservation.status != Reservation.Status.CONFIRMED:
        raise ReservationConflict("Требуется подтверждённое бронирование.")
    if not (reservation.starts_at <= timezone.now() < reservation.ends_at):
        raise ReservationConflict("Бронирование сейчас не действует.")
    if not _fits_table(table, reservation.party_size):
        raise ReservationConflict("Превышена вместимость стола.")
    if _has_active_orders(table) or table.reservations.filter(
        status=Reservation.Status.SEATED
    ).exists():
        raise ReservationConflict("Стол уже занят.")

    assignment = shift.table_assignments.filter(
        table=table, ended_at__isnull=True
    ).select_related("waiter__user").first()
    if assignment is None:
        try:
            assign_table(table.pk)
        except ShiftConflict as exc:
            raise ReservationConflict(str(exc)) from None
    elif (
        assignment.waiter.role != EmployeeProfile.Role.WAITER
        or not assignment.waiter.user.is_active
        or not shift.employees.filter(employee_id=assignment.waiter_id).exists()
    ):
        raise ReservationConflict("Назначьте стол активному официанту смены.")

    reservation.shift = shift
    reservation.status = Reservation.Status.SEATED
    reservation.save(update_fields=["shift", "status"])
    return reservation


@transaction.atomic
def cancel_reservation(reservation_id):
    # Для занятого стола требуется та же блокировка смены, что и при заказе.
    try:
        shift = get_current_shift(lock=True)
    except Shift.DoesNotExist:
        shift = None

    reservation, table = _lock_reservation(reservation_id)
    if reservation.status in (
        Reservation.Status.CANCELLED, Reservation.Status.COMPLETED,
    ):
        raise ReservationConflict("Бронирование уже завершено или отменено.")
    if reservation.status == Reservation.Status.SEATED:
        if shift is None or shift.pk != reservation.shift_id:
            raise ReservationConflict("Смена изменилась. Повторите запрос.")
        if _has_active_orders(table):
            raise ReservationConflict("У стола есть действующие заказы.")
        shift.table_assignments.filter(
            table=table, ended_at__isnull=True
        ).update(ended_at=timezone.now())

    reservation.status = Reservation.Status.CANCELLED
    reservation.save(update_fields=["status"])
    return reservation
