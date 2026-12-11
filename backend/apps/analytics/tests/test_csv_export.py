import codecs
import csv
from io import StringIO

from django.test import SimpleTestCase

from apps.analytics.csv_export import REPORT_COLUMNS, export_report


def read_csv(response):
    text = response.content.decode("utf-8-sig")
    return list(csv.reader(StringIO(text, newline="")))


class ExportReportTest(SimpleTestCase):
    def test_summary_download_contains_bom_and_preserves_money(self):
        response = export_report(
            "summary",
            {
                "revenue": "310.20",
                "created_orders": 3,
                "paid_orders": 2,
                "completed_orders": 2,
                "cancelled_orders": 1,
                "average_check": "155.10",
                "dishes_sold": 5,
            },
        )

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="maison-summary.csv"',
        )
        self.assertTrue(response.content.startswith(codecs.BOM_UTF8))
        headers, row = read_csv(response)
        self.assertEqual(headers[0], "Выручка")
        self.assertEqual(row, ["310.20", "3", "2", "2", "1", "155.10", "5"])

    def test_dish_name_preserves_cyrillic_quotes_and_commas(self):
        name = 'Салат "Овощной", порция'
        response = export_report("dishes", [{
            "dish_id": 2,
            "name": name,
            "category": None,
            "quantity_sold": 3,
            "revenue": "80.25",
        }])
        self.assertEqual(read_csv(response)[1], ["2", name, "", "3", "80.25"])

    def test_dish_text_escapes_formula_prefixes_and_preserves_cell_boundaries(self):
        for name in ("=1+1", " +1", "-1", "@", "\t1", "\u200b＝1", "\n1"):
            with self.subTest(name=name):
                response = export_report("dishes", [{
                    "dish_id": 3,
                    "name": name,
                    "category": 'Горячее, "Супы"',
                    "quantity_sold": 1,
                    "revenue": "10.00",
                }])
                self.assertEqual(
                    read_csv(response)[1],
                    ["3", "'" + name, 'Горячее, "Супы"', "1", "10.00"],
                )

    def test_waiter_names_are_safe_and_nullable_shift_date_is_blank(self):
        waiters = export_report("waiters", [{
            "waiter_id": 7,
            "first_name": "Иван",
            "last_name": "\ufeff+1",
            "served_orders": 2,
            "completed_orders": 1,
            "revenue": "70.00",
            "average_check": "35.00",
        }])
        shifts = export_report("shifts", [{
            "shift_id": 10,
            "opened_at": "2026-12-10T08:00:00+06:00",
            "closed_at": None,
            "order_count": 5,
            "paid_orders": 0,
            "revenue": "0.00",
            "average_check": "0.00",
        }])
        self.assertEqual(
            read_csv(waiters)[1], ["7", "Иван", "'\ufeff+1", "2", "1", "70.00", "35.00"]
        )
        self.assertEqual(
            read_csv(shifts)[1],
            ["10", "2026-12-10T08:00:00+06:00", "", "5", "0", "0.00", "0.00"],
        )

    def test_empty_detail_reports_still_have_column_headers(self):
        for report in ("dishes", "payment-methods", "shifts", "waiters"):
            with self.subTest(report=report):
                headers = [label for _, label in REPORT_COLUMNS[report]]
                self.assertEqual(read_csv(export_report(report, [])), [headers])
