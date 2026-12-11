import csv
from unicodedata import category

from django.http import HttpResponse


REPORT_COLUMNS = {
    "summary": (
        ("revenue", "Выручка"),
        ("created_orders", "Создано заказов"),
        ("paid_orders", "Оплачено заказов"),
        ("completed_orders", "Завершено заказов"),
        ("cancelled_orders", "Отменено заказов"),
        ("average_check", "Средний чек"),
        ("dishes_sold", "Продано единиц блюд"),
    ),
    "dishes": (
        ("dish_id", "ID блюда"),
        ("name", "Блюдо"),
        ("category", "Категория"),
        ("quantity_sold", "Продано единиц"),
        ("revenue", "Выручка"),
    ),
    "payment-methods": (
        ("method", "Код способа оплаты"),
        ("method_name", "Способ оплаты"),
        ("payment_count", "Количество оплат"),
        ("amount", "Сумма оплат"),
        ("revenue_percent", "Доля выручки (%)"),
    ),
    "shifts": (
        ("shift_id", "ID смены"),
        ("opened_at", "Открыта"),
        ("closed_at", "Закрыта"),
        ("order_count", "Количество заказов"),
        ("paid_orders", "Оплачено заказов"),
        ("revenue", "Выручка"),
        ("average_check", "Средний чек"),
    ),
    "waiters": (
        ("waiter_id", "ID официанта"),
        ("first_name", "Имя"),
        ("last_name", "Фамилия"),
        ("served_orders", "Обслужено заказов"),
        ("completed_orders", "Завершено заказов"),
        ("revenue", "Выручка"),
        ("average_check", "Средний чек"),
    ),
}
TEXT_FIELDS = {
    "category", "first_name", "last_name", "method", "method_name", "name",
}


def _safe_csv_text(value):
    if value is None:
        return None

    for character in value:
        if character in "=+-@＝＋－＠\t\r\n":
            return "'" + value
        if not character.isspace() and category(character) not in {"Cc", "Cf"}:
            break
    return value


def export_report(report, serialized_data):
    columns = REPORT_COLUMNS[report]
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    filename = f"maison-{report}.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")

    writer = csv.writer(response)
    writer.writerow([label for _, label in columns])
    rows = [serialized_data] if report == "summary" else serialized_data
    for row in rows:
        writer.writerow([
            _safe_csv_text(row[field]) if field in TEXT_FIELDS else row[field]
            for field, _ in columns
        ])
    return response
