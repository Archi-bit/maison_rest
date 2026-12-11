from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db.models import CharField, Count, F, Q, Sum, Value
from django.utils import timezone

from apps.orders.models import Order, OrderItem, Payment, PreparationStatus
from apps.shifts.models import Shift
from apps.staff.models import EmployeeProfile


ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _date_filter(field, date_from, date_to):
    bounds = {}
    tz = timezone.get_current_timezone()
    if date_from is not None and date_from > date.min:
        bounds[f"{field}__gte"] = datetime.combine(date_from, time.min, tz)
    if date_to is not None and date_to < date.max:
        next_day = date_to + timedelta(days=1)
        bounds[f"{field}__lt"] = datetime.combine(next_day, time.min, tz)
    return Q(**bounds)


def _ratio(numerator, denominator, multiplier=1):
    if not denominator:
        return ZERO
    with localcontext(prec=56):
        return (Decimal(numerator) * multiplier / denominator).quantize(
            CENT, rounding=ROUND_HALF_UP
        )


def _payments(date_from, date_to, shift_id):
    payments = Payment.objects.filter(
        _date_filter("paid_at", date_from, date_to), status=Payment.Status.PAID
    )
    if shift_id is not None:
        payments = payments.filter(order__shift_id=shift_id)
    return payments


def _sold_items(payments):
    return OrderItem.objects.filter(
        order_id__in=payments.values("order_id")
    ).exclude(preparation_status=PreparationStatus.CANCELLED)


def _payment_totals(payments):
    totals = payments.aggregate(
        revenue=Sum("amount", default=ZERO), paid_orders=Count("pk")
    )
    totals["average_check"] = _ratio(totals["revenue"], totals["paid_orders"])
    return totals


def summary(date_from, date_to, shift_id=None):
    order_dates = _date_filter("created_at", date_from, date_to)
    orders = Order.objects.filter(order_dates)
    if shift_id is not None:
        orders = orders.filter(shift_id=shift_id)
    order_totals = orders.aggregate(
        created_orders=Count("pk"),
        completed_orders=Count("pk", filter=Q(status=Order.Status.COMPLETED)),
        cancelled_orders=Count("pk", filter=Q(status=Order.Status.CANCELLED)),
    )
    payments = _payments(date_from, date_to, shift_id)
    item_totals = _sold_items(payments).aggregate(
        dishes_sold=Sum("quantity", default=0)
    )
    return {**order_totals, **_payment_totals(payments), **item_totals}


def popular_dishes(
    date_from, date_to, shift_id=None, sort="quantity", limit=10
):
    payments = _payments(date_from, date_to, shift_id)
    sort_field = "quantity_sold" if sort == "quantity" else "revenue"
    return (
        _sold_items(payments)
        .values("dish_id", name=F("dish__name"))
        .annotate(
            quantity_sold=Sum("quantity"),
            revenue=Sum("line_total"),
            category=Value(None, output_field=CharField()),
        )
        .order_by(f"-{sort_field}", "dish_id")[:limit]
    )


def payment_methods(date_from, date_to, shift_id=None):
    totals = _payments(date_from, date_to, shift_id).values("method").annotate(
        payment_count=Count("pk"), amount=Sum("amount")
    )
    by_method = {row["method"]: row for row in totals}
    with localcontext(prec=56):
        revenue = sum((row["amount"] for row in by_method.values()), ZERO)
    report = []
    for method, label in Payment.Method.choices:
        row = by_method.get(method, {"payment_count": 0, "amount": ZERO})
        report.append({
            **row,
            "method": method,
            "method_name": label,
            "revenue_percent": _ratio(row["amount"], revenue, multiplier=100),
        })
    return report


def _grouped_payments(date_from, date_to, shift_id=None):
    paid_filter = (
        Q(order__payment__status=Payment.Status.PAID)
        & _date_filter("order__payment__paid_at", date_from, date_to)
    )
    if shift_id is not None:
        paid_filter &= Q(order__shift_id=shift_id)
    return {
        "paid_orders": Count("order__payment", filter=paid_filter),
        "revenue": Sum(
            "order__payment__amount", filter=paid_filter, default=ZERO
        ),
    }


def _with_average_check(rows):
    return [
        {**row, "average_check": _ratio(row["revenue"], row["paid_orders"])}
        for row in rows
    ]


def shift_statistics(date_from, date_to, shift_id=None):
    shifts = Shift.objects.all()
    if shift_id is not None:
        shifts = shifts.filter(pk=shift_id)
    # A shift can span several days, while its counts use event dates.
    if date_from is not None and date_from > date.min:
        tz = timezone.get_current_timezone()
        start = datetime.combine(date_from, time.min, tz)
        overlaps_start = Q(closed_at__gte=start) | Q(closed_at__isnull=True)
        shifts = shifts.filter(overlaps_start)
    shifts = shifts.filter(_date_filter("opened_at", None, date_to))
    order_dates = _date_filter("order__created_at", date_from, date_to)
    rows = shifts.values("opened_at", "closed_at", shift_id=F("pk")).annotate(
        order_count=Count("order", filter=order_dates),
        **_grouped_payments(date_from, date_to),
    ).order_by("-opened_at", "-shift_id")
    return _with_average_check(rows)


def waiter_statistics(date_from, date_to, shift_id=None):
    order_filter = _date_filter("order__created_at", date_from, date_to)
    if shift_id is not None:
        order_filter &= Q(order__shift_id=shift_id)
    cancelled = Q(order__status=Order.Status.CANCELLED)
    completed = Q(order__status=Order.Status.COMPLETED)
    rows = (
        EmployeeProfile.objects.filter(role=EmployeeProfile.Role.WAITER)
        .values(
            waiter_id=F("pk"),
            first_name=F("user__first_name"),
            last_name=F("user__last_name"),
        )
        .annotate(
            served_orders=Count("order", filter=order_filter & ~cancelled),
            completed_orders=Count("order", filter=order_filter & completed),
            **_grouped_payments(date_from, date_to, shift_id),
        )
        .filter(Q(served_orders__gt=0) | Q(paid_orders__gt=0))
        .order_by("-served_orders", "waiter_id")
    )
    return _with_average_check(rows)


def compare_periods(date_from, date_to, shift_id=None):
    days = (date_to - date_from).days + 1
    previous_from = date_from - timedelta(days=days)
    previous_to = date_from - timedelta(days=1)
    current = _payment_totals(_payments(date_from, date_to, shift_id))
    previous = _payment_totals(_payments(previous_from, previous_to, shift_id))
    comparison = {
        "current_period": {"date_from": date_from, "date_to": date_to},
        "previous_period": {
            "date_from": previous_from, "date_to": previous_to,
        },
    }
    with localcontext(prec=56):
        for metric, current_value in current.items():
            previous_value = previous[metric]
            difference = current_value - previous_value
            comparison[metric] = {
                "current": current_value,
                "previous": previous_value,
                "difference": difference,
                "percent_change": (
                    _ratio(difference, previous_value, multiplier=100)
                    if previous_value else None
                ),
            }
    return comparison
