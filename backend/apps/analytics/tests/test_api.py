import csv
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.utils.dateparse import parse_datetime
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.analytics import services
from apps.catalog.models import Dish
from apps.orders.models import Order, Payment, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.shifts.services import reassign_table
from apps.staff.models import EmployeeProfile


class AnalyticsAPITest(APITestCase):
    prefix = "/api/v1/analytics/"
    period = {"date_from": "2026-01-05", "date_to": "2026-01-05"}
    day_start = datetime(2026, 1, 5, tzinfo=ZoneInfo("Asia/Bishkek"))
    day_end = day_start + timedelta(days=1)
    shift_change = day_start + timedelta(hours=12)

    @classmethod
    def make_employee(cls, username, role, **user_fields):
        user = get_user_model().objects.create_user(
            username=username, **user_fields
        )
        return EmployeeProfile.objects.create(user=user, role=role)

    @classmethod
    def order_at(cls, shift, employee, created_at, status, total):
        order = Order.objects.create(
            shift=shift, employee=employee, table=cls.table,
            status=status, total=total,
        )
        Order.objects.filter(pk=order.pk).update(created_at=created_at)
        return order

    @classmethod
    def pay_at(cls, order, method, paid_at):
        payment = Payment.objects.create(
            order=order, amount=order.total, method=method,
            registered_by=cls.admin,
        )
        Payment.objects.filter(pk=payment.pk).update(paid_at=paid_at)

    @classmethod
    def setUpTestData(cls):
        cls.owner = cls.make_employee("owner", EmployeeProfile.Role.OWNER)
        cls.admin = cls.make_employee("admin", EmployeeProfile.Role.ADMIN)
        cls.waiter = cls.make_employee(
            "waiter", EmployeeProfile.Role.WAITER,
            first_name="Айжан", last_name="Садыкова",
        )
        cls.other_waiter = cls.make_employee(
            "other_waiter", EmployeeProfile.Role.WAITER,
            first_name="Данияр", last_name="Касымов",
        )
        cls.cook = cls.make_employee("cook", EmployeeProfile.Role.COOK)
        cls.inactive = cls.make_employee("inactive", EmployeeProfile.Role.ADMIN)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.table = Table.objects.create(number=1)
        cls.old_shift = Shift.objects.create(
            opened_by=cls.owner,
            opened_at=cls.day_start - timedelta(days=1),
            closed_by=cls.owner, closed_at=cls.shift_change,
            status=Shift.Status.CLOSED,
        )
        cls.shift = Shift.objects.create(
            opened_by=cls.owner, opened_at=cls.shift_change
        )
        cls.soup = Dish.objects.create(name="Тыквенный суп", price="99.00")
        cls.fish = Dish.objects.create(name="Рыба", price="500.00")
        tea = Dish.objects.create(name="Чай", price="200.00")

        previous_order = cls.order_at(
            cls.old_shift, cls.waiter, cls.old_shift.opened_at,
            Order.Status.COMPLETED, "50.00",
        )
        previous_order.items.create(dish=cls.soup, quantity=5, unit_price="10.00")
        cls.pay_at(previous_order, Payment.Method.QR, cls.old_shift.opened_at)

        midnight_order = cls.order_at(
            cls.old_shift, cls.waiter, cls.day_start - timedelta(microseconds=1),
            Order.Status.COMPLETED, "80.00",
        )
        midnight_order.items.create(dish=cls.soup, quantity=2, unit_price="10.00")
        midnight_order.items.create(dish=cls.fish, quantity=1, unit_price="60.00")
        midnight_order.items.create(
            dish=tea, quantity=50, unit_price="99.00",
            preparation_status=PreparationStatus.CANCELLED,
        )
        cls.pay_at(midnight_order, Payment.Method.CASH, cls.day_start)

        last_payment = cls.day_end - timedelta(microseconds=1)
        paid_order = cls.order_at(
            cls.shift, cls.other_waiter, cls.shift_change,
            Order.Status.COMPLETED, "120.00",
        )
        paid_order.items.create(dish=cls.soup, quantity=2, unit_price="20.00")
        paid_order.items.create(dish=cls.fish, quantity=1, unit_price="80.00")
        cls.pay_at(paid_order, Payment.Method.CARD, last_payment)

        unpaid = cls.order_at(
            cls.shift, cls.waiter, cls.shift_change, Order.Status.NEW, "990.00"
        )
        unpaid.items.create(dish=cls.soup, quantity=99, unit_price="10.00")
        cls.order_at(
            cls.shift, cls.other_waiter, cls.shift_change,
            Order.Status.CANCELLED, "0.00",
        )

        following_order = cls.order_at(
            cls.shift, cls.other_waiter, cls.day_end,
            Order.Status.COMPLETED, "30.00",
        )
        following_order.items.create(dish=cls.soup, quantity=3, unit_price="10.00")
        cls.pay_at(following_order, Payment.Method.QR, cls.day_end)

    def setUp(self):
        self.authenticate(self.owner.user)

    def authenticate(self, user):
        access = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def get_report(self, report, query=None):
        if query is None:
            query = self.period
        return self.client.get(f"{self.prefix}{report}/", query)

    def report_json(self, report, query=None):
        response = self.get_report(report, query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_summary_counts_order_creation_and_uses_only_successful_payments(self):
        self.assertEqual(
            self.report_json("summary"),
            {
                "revenue": "200.00", "created_orders": 3, "paid_orders": 2,
                "completed_orders": 1, "cancelled_orders": 1,
                "average_check": "100.00", "dishes_sold": 6,
            },
        )

    def test_dishes_use_snapshot_prices_and_exclude_unpaid_or_cancelled_lines(self):
        self.assertEqual(
            self.report_json("dishes", {**self.period, "sort": "quantity"}),
            [
                {
                    "dish_id": self.soup.pk, "name": self.soup.name,
                    "category": None, "quantity_sold": 4, "revenue": "60.00",
                },
                {
                    "dish_id": self.fish.pk, "name": self.fish.name,
                    "category": None, "quantity_sold": 2, "revenue": "140.00",
                },
            ],
        )
        top = self.report_json(
            "dishes", {**self.period, "sort": "revenue", "limit": 1}
        )
        self.assertEqual([dish["dish_id"] for dish in top], [self.fish.pk])

    def test_payment_methods_show_amounts_counts_and_revenue_shares(self):
        self.assertEqual(
            self.report_json("payment-methods"),
            [
                {
                    "method": Payment.Method.CASH,
                    "method_name": Payment.Method.CASH.label,
                    "payment_count": 1, "amount": "80.00",
                    "revenue_percent": "40.00",
                },
                {
                    "method": Payment.Method.CARD,
                    "method_name": Payment.Method.CARD.label,
                    "payment_count": 1, "amount": "120.00",
                    "revenue_percent": "60.00",
                },
                {
                    "method": Payment.Method.QR,
                    "method_name": Payment.Method.QR.label,
                    "payment_count": 0, "amount": "0.00",
                    "revenue_percent": "0.00",
                },
            ],
        )

    def test_shift_reports_orders_and_revenue_independently_across_midnight(self):
        shifts = {
            shift["shift_id"]: shift
            for shift in self.report_json("shifts")
        }
        self.assertEqual(set(shifts), {self.old_shift.pk, self.shift.pk})
        old_shift = shifts[self.old_shift.pk]
        self.assertEqual(
            parse_datetime(old_shift.pop("opened_at")), self.old_shift.opened_at
        )
        self.assertEqual(
            parse_datetime(old_shift.pop("closed_at")), self.shift_change
        )
        self.assertEqual(
            old_shift,
            {
                "shift_id": self.old_shift.pk, "order_count": 0,
                "paid_orders": 1, "revenue": "80.00", "average_check": "80.00",
            },
        )

        selected = self.report_json(
            "shifts", {**self.period, "shift_id": self.shift.pk}
        )
        self.assertEqual(len(selected), 1)
        active_shift = selected[0]
        self.assertEqual(
            parse_datetime(active_shift.pop("opened_at")), self.shift_change
        )
        self.assertIsNone(active_shift.pop("closed_at"))
        self.assertEqual(
            active_shift,
            {
                "shift_id": self.shift.pk, "order_count": 3,
                "paid_orders": 1, "revenue": "120.00", "average_check": "120.00",
            },
        )

    def test_waiter_report_counts_only_orders_for_each_responsible_waiter(self):
        waiters = {
            waiter["waiter_id"]: waiter
            for waiter in self.report_json("waiters")
        }
        self.assertEqual(
            waiters,
            {
                self.waiter.pk: {
                    "waiter_id": self.waiter.pk, "first_name": "Айжан",
                    "last_name": "Садыкова", "served_orders": 1,
                    "completed_orders": 0, "revenue": "80.00",
                    "average_check": "80.00",
                },
                self.other_waiter.pk: {
                    "waiter_id": self.other_waiter.pk, "first_name": "Данияр",
                    "last_name": "Касымов", "served_orders": 1,
                    "completed_orders": 1, "revenue": "120.00",
                    "average_check": "120.00",
                },
            },
        )

    def test_transferred_order_is_counted_once_for_the_new_waiter(self):
        for waiter in (self.waiter, self.other_waiter):
            ShiftEmployee.objects.create(shift=self.shift, employee=waiter)
        TableAssignment.objects.create(
            shift=self.shift, table=self.table, waiter=self.waiter
        )
        order = self.order_at(
            self.shift, self.waiter, self.shift_change,
            Order.Status.SERVED, "20.00",
        )
        self.pay_at(order, Payment.Method.CASH, self.shift_change)
        reassign_table(self.table.pk, self.other_waiter.pk)

        waiters = {
            waiter["waiter_id"]: waiter
            for waiter in self.report_json("waiters")
        }
        new_waiter = waiters[self.other_waiter.pk]
        self.assertEqual(new_waiter["served_orders"], 3)
        self.assertEqual(new_waiter["completed_orders"], 1)
        self.assertEqual(new_waiter["revenue"], "140.00")
        self.assertEqual(new_waiter["average_check"], "70.00")
        old_waiter = waiters[self.waiter.pk]
        self.assertEqual(old_waiter["served_orders"], 0)
        self.assertEqual(old_waiter["revenue"], "80.00")

    def test_inclusive_range_uses_bishkek_midnight(self):
        for day, expected in (
            ("2026-01-04", ("50.00", 2, 1)),
            ("2026-01-05", ("200.00", 3, 2)),
            ("2026-01-06", ("30.00", 1, 1)),
        ):
            with self.subTest(day=day):
                summary = self.report_json(
                    "summary", {"date_from": day, "date_to": day}
                )
                self.assertEqual(
                    (
                        summary["revenue"], summary["created_orders"],
                        summary["paid_orders"],
                    ),
                    expected,
                )

    def test_presets_are_calendar_days_ending_today(self):
        anchor = self.day_start + timedelta(hours=9)
        older_date = self.day_start - timedelta(days=10)
        older_shift = Shift.objects.create(
            opened_by=self.owner, opened_at=older_date,
            closed_at=older_date + timedelta(hours=8),
            status=Shift.Status.CLOSED,
        )
        older_order = self.order_at(
            older_shift, self.waiter, older_date,
            Order.Status.COMPLETED, "10.00",
        )
        self.pay_at(older_order, Payment.Method.CASH, older_date)
        with patch("django.utils.timezone.now", return_value=anchor):
            default = self.report_json("summary", {})
            today = self.report_json("summary", {"period": "today"})
            week = self.report_json("summary", {"period": "7d"})
            month = self.report_json("summary", {"period": "30d"})
        self.assertEqual(default, today)
        self.assertEqual(today["revenue"], "200.00")
        self.assertEqual(week["revenue"], "250.00")
        self.assertEqual(week["average_check"], "83.33")
        self.assertEqual(month["revenue"], "260.00")

    def test_shift_filter_works_alone_and_with_date_range(self):
        entire_shift = self.report_json("summary", {"shift_id": self.shift.pk})
        self.assertEqual(entire_shift["revenue"], "150.00")
        self.assertEqual(entire_shift["created_orders"], 4)
        self.assertEqual(entire_shift["paid_orders"], 2)

        single_day = self.report_json(
            "summary", {**self.period, "shift_id": self.shift.pk}
        )
        self.assertEqual(single_day["revenue"], "120.00")
        self.assertEqual(single_day["created_orders"], 3)
        self.assertEqual(single_day["paid_orders"], 1)
        unknown = self.get_report("summary", {"shift_id": self.shift.pk + 100})
        self.assertEqual(unknown.status_code, 404)

    def test_comparison_uses_adjacent_periods_of_the_same_length(self):
        comparison = self.report_json("compare")
        self.assertEqual(comparison["current_period"], self.period)
        self.assertEqual(comparison["previous_period"], {
            "date_from": "2026-01-04", "date_to": "2026-01-04",
        })
        self.assertEqual(comparison["revenue"], {
            "current": "200.00", "previous": "50.00",
            "difference": "150.00", "percent_change": "300.00",
        })
        self.assertEqual(comparison["paid_orders"], {
            "current": 2, "previous": 1, "difference": 1, "percent_change": "100.00",
        })
        self.assertEqual(comparison["average_check"], {
            "current": "100.00", "previous": "50.00",
            "difference": "50.00", "percent_change": "100.00",
        })
        two_days = self.report_json("compare", {
            "date_from": "2026-01-05", "date_to": "2026-01-06",
        })
        self.assertEqual(two_days["previous_period"], {
            "date_from": "2026-01-03", "date_to": "2026-01-04",
        })
        self.assertEqual(two_days["revenue"]["current"], "230.00")
        self.assertEqual(two_days["revenue"]["previous"], "50.00")

    def test_comparison_returns_negative_difference_when_revenue_falls(self):
        comparison = self.report_json(
            "compare", {"date_from": "2026-01-06", "date_to": "2026-01-06"}
        )
        self.assertEqual(comparison["revenue"], {
            "current": "30.00", "previous": "200.00",
            "difference": "-170.00", "percent_change": "-85.00",
        })

    def test_empty_period_has_zero_metrics_and_undefined_percent_change(self):
        empty = {"date_from": "2025-12-31", "date_to": "2025-12-31"}
        self.assertEqual(
            self.report_json("summary", empty),
            {
                "revenue": "0.00", "created_orders": 0, "paid_orders": 0,
                "completed_orders": 0, "cancelled_orders": 0,
                "average_check": "0.00", "dishes_sold": 0,
            },
        )
        self.assertEqual(self.report_json("dishes", empty), [])
        self.assertEqual(self.report_json("waiters", empty), [])
        self.assertEqual(self.report_json("shifts", empty), [])
        methods = self.report_json("payment-methods", empty)
        self.assertEqual(len(methods), 3)
        for method in methods:
            self.assertEqual(method["payment_count"], 0)
            self.assertEqual(method["amount"], "0.00")
            self.assertEqual(method["revenue_percent"], "0.00")

        first_income = {"date_from": "2026-01-04", "date_to": "2026-01-04"}
        comparison = self.report_json("compare", first_income)
        self.assertEqual(comparison["revenue"]["difference"], "50.00")
        for metric in ("revenue", "paid_orders", "average_check"):
            self.assertIsNone(comparison[metric]["percent_change"])

    def test_invalid_filters_return_400(self):
        invalid = (
            ("summary", {"period": "year"}),
            ("summary", {"date_from": "bad", "date_to": "2026-01-05"}),
            ("summary", {"date_from": "2026-01-05"}),
            ("summary", {"date_to": "2026-01-05"}),
            ("summary", {"date_from": "2026-01-06", "date_to": "2026-01-05"}),
            ("summary", {**self.period, "period": "today"}),
            ("summary", {"shift_id": 0}),
            ("dishes", {**self.period, "sort": "name"}),
            ("dishes", {**self.period, "limit": 0}),
            ("dishes", {**self.period, "limit": 101}),
            ("compare", {"shift_id": self.shift.pk}),
            ("export/dishes", {**self.period, "limit": -1}),
        )
        for report, filters in invalid:
            with self.subTest(report=report, filters=filters):
                self.assertEqual(self.get_report(report, filters).status_code, 400)
        self.assertEqual(self.get_report("export/unknown").status_code, 404)

    def test_csv_matches_all_json_reports_and_filters(self):
        columns = {
            "summary": (
                "revenue", "created_orders", "paid_orders", "completed_orders",
                "cancelled_orders", "average_check", "dishes_sold",
            ),
            "dishes": ("dish_id", "name", "category", "quantity_sold", "revenue"),
            "payment-methods": (
                "method", "method_name", "payment_count", "amount", "revenue_percent",
            ),
            "shifts": (
                "shift_id", "opened_at", "closed_at", "order_count",
                "paid_orders", "revenue", "average_check",
            ),
            "waiters": (
                "waiter_id", "first_name", "last_name", "served_orders",
                "completed_orders", "revenue", "average_check",
            ),
        }
        for report, fields in columns.items():
            with self.subTest(report=report):
                query = {**self.period, "shift_id": self.shift.pk}
                if report == "dishes":
                    query.update(sort="revenue", limit=1)
                response = self.get_report(f"export/{report}", query)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response["Content-Type"].startswith("text/csv"))
                disposition = response["Content-Disposition"]
                self.assertIn("attachment", disposition)
                self.assertIn(".csv", disposition)
                body = (
                    b"".join(response.streaming_content)
                    if response.streaming else response.content
                )
                self.assertTrue(body.startswith(b"\xef\xbb\xbf"))
                content = body.decode("utf-8-sig")
                self.assertRegex(content, r"[А-Яа-яЁё]")
                csv_rows = list(csv.reader(StringIO(content)))
                self.assertEqual(len(csv_rows[0]), len(fields))

                entries = self.report_json(report, query)
                if report == "summary":
                    entries = [entries]
                expected = [
                    ["" if entry[name] is None else str(entry[name]) for name in fields]
                    for entry in entries
                ]
                self.assertEqual(csv_rows[1:], expected)

    def test_csv_accept_header_supports_download_and_json_errors(self):
        url = f"{self.prefix}export/summary/"
        download = self.client.get(url, self.period, HTTP_ACCEPT="text/csv")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "text/csv; charset=utf-8")

        invalid = self.client.get(url, {"period": "year"}, HTTP_ACCEPT="text/csv")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid["Content-Type"], "application/json")
        self.assertIn("period", invalid.json())

        self.client.credentials()
        anonymous = self.client.get(url, self.period, HTTP_ACCEPT="text/csv")
        self.assertEqual(anonymous.status_code, 401)
        self.assertEqual(anonymous["Content-Type"], "application/json")
        self.assertIn("detail", anonymous.json())

    def test_each_grouped_report_executes_a_single_query(self):
        day = self.day_start.date()
        for calculate in (
            services.popular_dishes,
            services.payment_methods,
            services.shift_statistics,
            services.waiter_statistics,
        ):
            with self.subTest(report=calculate.__name__), self.assertNumQueries(1):
                self.assertGreater(len(list(calculate(day, day))), 1)

    def test_only_active_owner_and_admin_can_read_or_export_reports(self):
        reports = (
            "summary", "dishes", "payment-methods", "shifts", "waiters", "compare",
            "export/summary", "export/dishes", "export/payment-methods",
            "export/shifts", "export/waiters",
        )
        inactive_access = RefreshToken.for_user(self.inactive.user).access_token
        get_user_model().objects.filter(pk=self.inactive.user_id).update(
            is_active=False
        )
        for user, status in (
            (self.owner.user, 200), (self.admin.user, 200),
            (self.waiter.user, 403), (self.cook.user, 403),
            (self.visitor, 403), (None, 401), (self.inactive.user, 401),
        ):
            if user is None:
                self.client.credentials()
            elif user == self.inactive.user:
                self.client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {inactive_access}"
                )
            else:
                self.authenticate(user)
            for report in reports:
                with self.subTest(user=user, report=report):
                    self.assertEqual(self.get_report(report).status_code, status)
