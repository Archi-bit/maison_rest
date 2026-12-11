from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Sum
from django.utils import timezone

from apps.catalog.models import Dish
from apps.orders.models import (
    CLOSED_ORDER_STATUSES, Order, OrderItem, Payment, PreparationStatus,
)
from apps.reservations.models import Reservation, Table
from apps.shifts.models import Shift, TableAssignment
from apps.shifts.services import MANAGER_ROLES, get_current_shift
from apps.staff.models import EmployeeProfile


KITCHEN_ORDER_STATUSES = (
    Order.Status.ACCEPTED, Order.Status.PREPARING, Order.Status.READY,
)


class OrderConflict(Exception):
    pass


class OrderAccessDenied(Exception):
    pass


def orders_for_employee(employee):
    orders = Order.objects.all()
    if employee.role in MANAGER_ROLES:
        return orders
    if employee.role == EmployeeProfile.Role.WAITER:
        # Назначения, закрытые вместе со сменой, сохраняют доступ к старым заказам.
        assignments = TableAssignment.objects.filter(
            Q(ended_at__isnull=True) | Q(ended_at=F("shift__closed_at")),
            shift_id=OuterRef("shift_id"),
            table_id=OuterRef("table_id"),
            waiter=employee,
        )
        return orders.filter(
            Q(Exists(assignments), completed_at__isnull=True)
            | Q(employee=employee, status__in=CLOSED_ORDER_STATUSES)
        )
    return orders.none()


@transaction.atomic
def create_order(employee, table_id, comment=""):
    try:
        shift = get_current_shift(lock=True)
    except Shift.DoesNotExist:
        raise OrderConflict("Рабочая смена не открыта.") from None

    table = Table.objects.select_for_update().filter(pk=table_id).first()
    if table is None:
        raise ValidationError({"table_id": "Стол не найден."})

    if employee.role not in MANAGER_ROLES:
        assignments = shift.table_assignments.filter(
            table=table, waiter=employee, ended_at__isnull=True
        )
        if (
            employee.role != EmployeeProfile.Role.WAITER
            or not assignments.exists()
        ):
            raise OrderAccessDenied("Стол не закреплён за вами.")

    now = timezone.now()
    has_current_booking = table.reservations.filter(
        status=Reservation.Status.CONFIRMED, starts_at__lte=now, ends_at__gt=now,
    ).exists()
    if has_current_booking and not table.reservations.filter(
        status=Reservation.Status.SEATED, shift=shift,
    ).exists():
        raise OrderConflict("Сначала отметьте посадку гостей по бронированию.")

    return Order.objects.create(
        table=table, employee=employee, shift=shift, comment=comment
    )


def _get_open_order(orders, order_id):
    # Передача стола берёт ту же блокировку до изменения заказов и прав.
    try:
        shift = Shift.objects.select_for_update(of=("self",)).get(
            order__pk=order_id
        )
    except Shift.DoesNotExist:
        raise Order.DoesNotExist from None
    order = orders.select_for_update().get(pk=order_id)
    if shift.status != Shift.Status.OPEN:
        raise OrderConflict("Смена заказа закрыта.")
    return order


def _get_service_order(employee, order_id):
    order = _get_open_order(orders_for_employee(employee), order_id)
    if order.status in (Order.Status.SERVED, *CLOSED_ORDER_STATUSES):
        raise OrderConflict("Заказ уже подан, завершён или отменён.")
    return order


def _get_editable_order(employee, order_id):
    order = _get_service_order(employee, order_id)
    if hasattr(order, "payment"):
        raise OrderConflict("Оплаченный заказ закрыт для редактирования.")
    return order


def _active_items(order):
    return order.items.exclude(preparation_status=PreparationStatus.CANCELLED)


def _sum_items(items):
    return items.aggregate(total=Sum("line_total"))["total"]


def _update_total(order):
    order.total = _sum_items(_active_items(order)) or Decimal("0.00")
    if order.sent_to_kitchen_at is not None:
        order.status = _kitchen_order_status(order)
    order.save(update_fields=["total", "status", "updated_at"])


@transaction.atomic
def update_order(employee, order_id, comment):
    order = _get_editable_order(employee, order_id)
    order.comment = comment
    order.save(update_fields=["comment", "updated_at"])
    return order


@transaction.atomic
def add_order_item(employee, order_id, dish_id, quantity, comment=""):
    order = _get_editable_order(employee, order_id)
    dish = (
        Dish.objects.select_for_update(no_key=True)
        .filter(pk=dish_id, is_available=True).first()
    )
    if dish is None:
        raise ValidationError({"dish_id": "Блюдо не найдено или недоступно."})

    item = order.items.create(
        dish=dish, quantity=quantity, unit_price=dish.price, comment=comment
    )
    _update_total(order)
    return item


@transaction.atomic
def update_order_item(employee, order_id, item_id, quantity):
    order = _get_editable_order(employee, order_id)
    item = order.items.select_related("dish").get(pk=item_id)
    _check_pending_item(item)
    item.quantity = quantity
    item.save(update_fields=["quantity"])
    item.refresh_from_db(fields=["line_total"])
    _update_total(order)
    return item


@transaction.atomic
def delete_order_item(employee, order_id, item_id):
    order = _get_editable_order(employee, order_id)
    item = order.items.get(pk=item_id)
    _check_pending_item(item)
    item.delete()
    _update_total(order)


@transaction.atomic
def register_payment(employee, order_id, method):
    if employee.role not in MANAGER_ROLES:
        raise OrderAccessDenied("Оплату регистрируют владелец и администратор.")

    order = _get_open_order(Order.objects.all(), order_id)
    if hasattr(order, "payment"):
        raise OrderConflict("Заказ уже оплачен.")
    if order.status in CLOSED_ORDER_STATUSES:
        raise OrderConflict("Заказ завершён или отменён.")
    amount = _sum_items(_active_items(order))
    if amount is None:
        raise OrderConflict("Пустой заказ оплатить нельзя.")
    if amount <= 0:
        raise OrderConflict("Сумма оплаты должна быть больше нуля.")
    if order.total != amount:
        order.total = amount
        order.save(update_fields=["total", "updated_at"])

    return Payment.objects.create(
        order=order, amount=amount, method=method, registered_by=employee,
    )


@transaction.atomic
def complete_order(employee, order_id):
    order = _get_open_order(orders_for_employee(employee), order_id)
    if order.status in CLOSED_ORDER_STATUSES:
        raise OrderConflict("Заказ уже завершён или отменён.")
    if not hasattr(order, "payment") or order.payment.amount != order.total:
        raise OrderConflict("Заказ должен быть полностью оплачен.")

    items = _active_items(order)
    if not items.exists() or items.exclude(
        preparation_status=PreparationStatus.SERVED
    ).exists():
        raise OrderConflict("Перед завершением подайте все активные позиции.")

    assignments = TableAssignment.objects.filter(
        shift_id=order.shift_id, table_id=order.table_id, ended_at__isnull=True
    )
    waiter_id = assignments.values_list("waiter_id", flat=True).first()
    if waiter_id is not None:
        order.employee_id = waiter_id
    order.status = Order.Status.COMPLETED
    order.completed_at = timezone.now()
    order.save(update_fields=["employee", "status", "completed_at", "updated_at"])

    active_table_orders = Order.objects.filter(
        shift_id=order.shift_id, table_id=order.table_id
    ).exclude(status__in=CLOSED_ORDER_STATUSES)
    if not active_table_orders.exists():
        assignments.update(ended_at=order.completed_at)
        Reservation.objects.filter(
            shift_id=order.shift_id, table_id=order.table_id,
            status=Reservation.Status.SEATED,
        ).update(status=Reservation.Status.COMPLETED)
    return order


def _check_pending_item(item):
    if item.preparation_status != PreparationStatus.PENDING:
        raise OrderConflict("Изменять можно только ожидающие позиции.")


def _kitchen_order_status(order):
    statuses = set(
        _active_items(order).order_by()
        .values_list("preparation_status", flat=True).distinct()
    )
    if statuses == {PreparationStatus.SERVED}:
        return Order.Status.SERVED
    cooked = {PreparationStatus.READY, PreparationStatus.SERVED}
    if statuses and statuses <= cooked:
        return Order.Status.READY
    if statuses & (cooked | {PreparationStatus.COOKING}):
        return Order.Status.PREPARING
    return Order.Status.ACCEPTED


@transaction.atomic
def send_order_to_kitchen(employee, order_id):
    order = _get_service_order(employee, order_id)
    now = timezone.now()
    queued = order.items.filter(
        queued_at__isnull=True, preparation_status=PreparationStatus.PENDING
    ).update(queued_at=now)
    if order.sent_to_kitchen_at is None and not queued:
        raise OrderConflict("В заказе нет позиций для кухни.")
    if queued:
        order.sent_to_kitchen_at = order.sent_to_kitchen_at or now
        order.status = _kitchen_order_status(order)
        order.save(
            update_fields=["sent_to_kitchen_at", "status", "updated_at"]
        )
    return order


def kitchen_queue():
    return (
        OrderItem.objects.filter(
            queued_at__isnull=False,
            order__status__in=KITCHEN_ORDER_STATUSES,
            order__shift__status=Shift.Status.OPEN,
        )
        .exclude(
            preparation_status__in=(
                PreparationStatus.SERVED, PreparationStatus.CANCELLED,
            )
        )
        .select_related("dish", "order__table")
        .order_by("queued_at", "pk")
    )


def ready_items_for_employee(employee):
    orders = orders_for_employee(employee).filter(
        shift__status=Shift.Status.OPEN, status__in=KITCHEN_ORDER_STATUSES,
    )
    return (
        OrderItem.objects.filter(
            order__in=orders, preparation_status=PreparationStatus.READY
        )
        .select_related("dish", "order__table")
        .order_by("cooking_finished_at", "pk")
    )


@transaction.atomic
def change_preparation_status(item_id, new_status):
    order_id = (
        OrderItem.objects.filter(queued_at__isnull=False)
        .values_list("order_id", flat=True).get(pk=item_id)
    )
    order = _get_open_order(Order.objects.all(), order_id)
    if order.status not in KITCHEN_ORDER_STATUSES:
        raise OrderConflict("Заказ отсутствует в кухонной очереди.")

    item = order.items.select_related("dish", "order__table").get(
        pk=item_id, queued_at__isnull=False
    )
    transitions = {
        (PreparationStatus.PENDING, PreparationStatus.COOKING):
            "cooking_started_at",
        (PreparationStatus.COOKING, PreparationStatus.READY):
            "cooking_finished_at",
    }
    timestamp = transitions.get((item.preparation_status, new_status))
    if timestamp is None:
        raise OrderConflict("Недопустимый переход статуса приготовления.")
    return _save_preparation_status(order, item, new_status, timestamp)


@transaction.atomic
def serve_order_item(employee, order_id, item_id):
    if employee.role != EmployeeProfile.Role.WAITER:
        raise OrderAccessDenied("Отмечать подачу может только официант.")
    order = _get_service_order(employee, order_id)
    item = order.items.select_related("dish", "order__table").get(pk=item_id)
    if item.preparation_status != PreparationStatus.READY:
        raise OrderConflict("Подать можно только готовую позицию.")
    return _save_preparation_status(
        order, item, PreparationStatus.SERVED, "served_at"
    )


def _save_preparation_status(order, item, new_status, timestamp_field):
    setattr(item, timestamp_field, timezone.now())
    item.preparation_status = new_status
    item.save(update_fields=["preparation_status", timestamp_field])
    order.status = _kitchen_order_status(order)
    order.save(update_fields=["status", "updated_at"])
    return item
