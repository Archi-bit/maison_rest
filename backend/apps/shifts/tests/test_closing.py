from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.orders.models import Order, Payment
from apps.reservations.models import Table
from apps.shifts.models import Shift, TableAssignment
from apps.staff.models import EmployeeProfile


def create_employee(username, role):
    user = get_user_model().objects.create_user(username=username)
    return EmployeeProfile.objects.create(user=user, role=role)


def authorization(user):
    return f"Bearer {RefreshToken.for_user(user).access_token}"


class CloseShiftAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = create_employee("owner", EmployeeProfile.Role.OWNER)
        cls.manager = create_employee("manager", EmployeeProfile.Role.ADMIN)
        cls.waiter = create_employee("waiter", EmployeeProfile.Role.WAITER)
        cls.cook = create_employee("cook", EmployeeProfile.Role.COOK)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.shift = Shift.objects.create(opened_by=cls.owner)
        cls.table = Table.objects.create(number=1)

    def setUp(self):
        self.authenticate(self.manager.user)

    def authenticate(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=authorization(user))

    def close_shift(self, shift_id):
        return self.client.post(
            reverse("shifts:close"), {"shift_id": shift_id}, format="json"
        )

    def closed_detail(self, shift_id):
        return self.client.get(
            reverse("shifts:closed-detail", kwargs={"shift_id": shift_id})
        )

    def test_close_records_manager_time_and_ends_only_active_assignments(self):
        previous = TableAssignment.objects.create(
            shift=self.shift, table=self.table, waiter=self.waiter,
        )
        previous.ended_at = previous.assigned_at
        previous.save(update_fields=["ended_at"])
        active = TableAssignment.objects.create(
            shift=self.shift, table=self.table, waiter=self.waiter,
        )
        for status in (Order.Status.COMPLETED, Order.Status.CANCELLED):
            Order.objects.create(
                shift=self.shift, table=self.table, employee=self.waiter,
                status=status,
            )

        response = self.close_shift(self.shift.pk)

        self.assertEqual(response.status_code, 200)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.status, Shift.Status.CLOSED)
        self.assertEqual(self.shift.closed_by, self.manager)
        self.assertGreaterEqual(self.shift.closed_at, active.assigned_at)
        self.assertEqual(response.json()["closed_by_id"], self.manager.pk)
        self.assertEqual(
            parse_datetime(response.json()["closed_at"]), self.shift.closed_at
        )
        previous.refresh_from_db()
        active.refresh_from_db()
        self.assertEqual(previous.ended_at, previous.assigned_at)
        self.assertEqual(active.ended_at, self.shift.closed_at)
        self.assertEqual(self.shift.order_set.count(), 2)
        self.assertEqual(
            self.client.get(reverse("shifts:current")).status_code, 404
        )

        detail = self.closed_detail(self.shift.pk)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), response.json())

    def test_close_rejects_unpaid_and_paid_unfinished_orders(self):
        assignment = TableAssignment.objects.create(
            shift=self.shift, table=self.table, waiter=self.waiter,
        )
        order = Order.objects.create(
            shift=self.shift, table=self.table, employee=self.waiter,
            total=Decimal("12.30"), status=Order.Status.SERVED,
        )

        unpaid = self.close_shift(self.shift.pk)
        self.assertEqual(unpaid.status_code, 409)
        self.assertIn("неоплаченные", unpaid.json()["detail"])
        Payment.objects.create(
            order=order, amount=order.total, method=Payment.Method.CARD,
            registered_by=self.manager,
        )
        paid = self.close_shift(self.shift.pk)
        self.assertEqual(paid.status_code, 409)
        self.assertIn("незавершённые", paid.json()["detail"])
        self.shift.refresh_from_db()
        assignment.refresh_from_db()
        self.assertEqual(self.shift.status, Shift.Status.OPEN)
        self.assertIsNone(self.shift.closed_at)
        self.assertIsNone(self.shift.closed_by)
        self.assertIsNone(assignment.ended_at)

    def test_close_rejects_retry_and_orders_use_only_the_next_open_shift(self):
        self.authenticate(self.owner.user)
        self.assertEqual(self.close_shift(self.shift.pk).status_code, 200)
        self.assertEqual(self.close_shift(self.shift.pk).status_code, 409)

        order_url = reverse("orders:list")
        order_payload = {"table_id": self.table.pk}
        rejected = self.client.post(order_url, order_payload, format="json")
        self.assertEqual(rejected.status_code, 409)
        self.assertFalse(Order.objects.exists())

        opened = self.client.post(reverse("shifts:open"))
        self.assertEqual(opened.status_code, 201)
        next_shift_id = opened.json()["id"]
        self.assertNotEqual(next_shift_id, self.shift.pk)
        self.assertEqual(self.close_shift(self.shift.pk).status_code, 409)
        next_shift = Shift.objects.get(pk=next_shift_id)
        self.assertEqual(next_shift.status, Shift.Status.OPEN)
        created = self.client.post(order_url, order_payload, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["shift_id"], next_shift_id)

    def test_missing_shift_and_invalid_id_return_clear_errors(self):
        self.assertEqual(self.close_shift(self.shift.pk + 1).status_code, 404)
        self.assertEqual(self.closed_detail(self.shift.pk).status_code, 404)
        response = self.client.post(reverse("shifts:close"), {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("shift_id", response.json())

    def test_only_active_managers_can_close_or_read_closed_shift(self):
        closed = Shift.objects.create(
            opened_by=self.owner, opened_at=self.shift.opened_at,
            closed_at=self.shift.opened_at, status=Shift.Status.CLOSED,
        )
        inactive = create_employee("inactive", EmployeeProfile.Role.ADMIN)
        inactive_header = authorization(inactive.user)
        inactive.user.is_active = False
        inactive.user.save(update_fields=["is_active"])
        for header, status in (
            (None, 401),
            (authorization(self.visitor), 403),
            (authorization(self.waiter.user), 403),
            (authorization(self.cook.user), 403),
            (inactive_header, 401),
        ):
            with self.subTest(header_present=bool(header), status=status):
                self.client.credentials(
                    **({"HTTP_AUTHORIZATION": header} if header else {})
                )
                close = self.close_shift(self.shift.pk)
                detail = self.closed_detail(closed.pk)
                self.assertEqual(close.status_code, status)
                self.assertEqual(detail.status_code, status)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.status, Shift.Status.OPEN)


class CloseShiftConcurrencyTest(TransactionTestCase):
    def setUp(self):
        manager = create_employee("manager", EmployeeProfile.Role.ADMIN)
        self.header = authorization(manager.user)
        self.shift = Shift.objects.create(opened_by=manager)
        table = Table.objects.create(number=1)
        self.close_request = (
            reverse("shifts:close"), {"shift_id": self.shift.pk},
        )
        self.create_request = (reverse("orders:list"), {"table_id": table.pk})

    def post_during_shift_lock(self, first_request, second_request):
        first_has_lock = Event()
        second_requests_lock = Event()

        def post(request, first):
            def coordinate_shift_lock(execute, sql, params, many, context):
                if "FOR UPDATE" not in sql or '"shifts_shift"' not in sql:
                    return execute(sql, params, many, context)
                if first:
                    queried = execute(sql, params, many, context)
                    first_has_lock.set()
                    if not second_requests_lock.wait(timeout=10):
                        raise AssertionError(
                            "Второй запрос не дошёл до блокировки смены."
                        )
                    return queried
                second_requests_lock.set()
                return execute(sql, params, many, context)

            try:
                with connection.execute_wrapper(coordinate_shift_lock):
                    url, payload = request
                    return APIClient().post(
                        url, payload, format="json",
                        HTTP_AUTHORIZATION=self.header,
                    )
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(post, first_request, True)
            self.assertTrue(
                first_has_lock.wait(timeout=10),
                "Первый запрос не заблокировал смену.",
            )
            second = executor.submit(post, second_request, False)
            return first.result(timeout=15), second.result(timeout=15)

    def test_close_commits_before_concurrent_order_can_be_created(self):
        closed, rejected = self.post_during_shift_lock(
            self.close_request, self.create_request,
        )

        self.assertEqual(closed.status_code, 200)
        self.assertEqual(rejected.status_code, 409)
        self.assertFalse(self.shift.order_set.exists())

    def test_close_checks_order_created_under_the_same_lock(self):
        created, rejected = self.post_during_shift_lock(
            self.create_request, self.close_request,
        )

        self.assertEqual(created.status_code, 201)
        self.assertEqual(rejected.status_code, 409)
        self.assertIn("неоплаченные", rejected.json()["detail"])
        self.assertEqual(self.shift.order_set.get().pk, created.json()["id"])
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.status, Shift.Status.OPEN)
