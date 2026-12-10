from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish
from apps.orders.models import Order, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, TableAssignment
from apps.staff.models import EmployeeProfile


class ServingAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for username, role in (
            ("manager", EmployeeProfile.Role.ADMIN),
            ("cook", EmployeeProfile.Role.COOK),
            ("waiter", EmployeeProfile.Role.WAITER),
            ("other_waiter", EmployeeProfile.Role.WAITER),
        ):
            user = get_user_model().objects.create_user(username=username)
            setattr(cls, username, EmployeeProfile.objects.create(
                user=user, role=role
            ))
        cls.shift = Shift.objects.create(opened_by=cls.manager)
        for number, waiter in ((1, cls.waiter), (2, cls.other_waiter)):
            table = Table.objects.create(number=number)
            TableAssignment.objects.create(
                shift=cls.shift, table=table, waiter=waiter
            )
        cls.order = cls.create_order(cls.waiter)
        cls.other_order = cls.create_order(cls.other_waiter)
        cls.dish = Dish.objects.create(name="Суп", price=Decimal("125.10"))

    @classmethod
    def create_order(cls, waiter):
        assignment = cls.shift.table_assignments.get(waiter=waiter)
        return Order.objects.create(
            table_id=assignment.table_id, shift=cls.shift, employee=waiter
        )

    def authenticate(self, employee):
        access = RefreshToken.for_user(employee.user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def add_item(self, order, preparation_status=PreparationStatus.PENDING):
        return order.items.create(
            dish=self.dish, quantity=2, unit_price=self.dish.price,
            preparation_status=preparation_status,
        )

    def serve(self, item, order=None):
        return self.client.post(reverse(
            "orders:serve-item", args=[(order or item.order).pk, item.pk]
        ))

    def prepare(self, order, items):
        self.authenticate(self.manager)
        self.assertEqual(self.client.post(reverse(
            "orders:send-to-kitchen", args=[order.pk]
        )).status_code, 200)
        self.authenticate(self.cook)
        for item in items:
            for route in ("kitchen-start", "kitchen-ready"):
                url = reverse(f"orders:{route}", args=[item.pk])
                response = self.client.post(url)
                self.assertEqual(response.status_code, 200)

    def ready_item_ids(self):
        response = self.client.get(reverse("orders:ready-items"))
        self.assertEqual(response.status_code, 200)
        return [item["id"] for item in response.json()]

    def test_ready_list_is_limited_to_own_tables_and_open_shift(self):
        item = self.add_item(self.order)
        other_item = self.add_item(self.other_order)
        self.prepare(self.order, [item])
        self.prepare(self.other_order, [other_item])
        self.add_item(self.order)

        self.authenticate(self.waiter)
        self.assertEqual(self.ready_item_ids(), [item.pk])
        self.authenticate(self.manager)
        self.assertCountEqual(self.ready_item_ids(), [item.pk, other_item.pk])
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        self.assertEqual(self.ready_item_ids(), [])

    def test_serving_updates_item_timestamp_and_order_status(self):
        first = self.add_item(self.order)
        second = self.add_item(self.order)
        cancelled = self.add_item(self.order, PreparationStatus.CANCELLED)
        self.prepare(self.order, [first, second])
        first.refresh_from_db()
        kitchen_times = (
            first.queued_at, first.cooking_started_at, first.cooking_finished_at,
        )

        self.authenticate(self.waiter)
        served = self.serve(first)

        self.assertEqual(served.status_code, 200)
        self.assertEqual(
            served.json()["preparation_status"], PreparationStatus.SERVED
        )
        self.assertIsNotNone(served.json()["served_at"])
        first.refresh_from_db()
        self.assertEqual(
            (
                first.queued_at, first.cooking_started_at,
                first.cooking_finished_at,
            ),
            kitchen_times,
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.READY)
        self.assertEqual(self.ready_item_ids(), [second.pk])
        self.assertEqual(self.serve(first).status_code, 409)
        self.assertEqual(self.serve(cancelled).status_code, 409)

        self.assertEqual(self.serve(second).status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.SERVED)
        self.assertEqual(self.ready_item_ids(), [])
        self.assertEqual(self.order.items.count(), 3)

    def test_waiter_cannot_serve_pending_cooking_or_foreign_items(self):
        pending = self.add_item(self.order)
        cooking = self.add_item(self.order, PreparationStatus.COOKING)
        other_item = self.add_item(self.other_order)
        self.prepare(self.other_order, [other_item])
        self.authenticate(self.waiter)

        self.assertEqual(self.serve(pending).status_code, 409)
        self.assertEqual(self.serve(cooking).status_code, 409)
        self.assertEqual(self.serve(other_item).status_code, 404)
        self.assertEqual(
            self.serve(other_item, order=self.order).status_code, 404
        )
        for item in (pending, cooking, other_item):
            item.refresh_from_db()
            self.assertIsNone(item.served_at)

    def test_only_active_waiter_can_serve(self):
        item = self.add_item(self.order)
        self.prepare(self.order, [item])
        for employee, expected in (
            (self.manager, 403), (self.cook, 403), (None, 401),
        ):
            self.client.credentials()
            if employee is not None:
                self.authenticate(employee)
            with self.subTest(employee=employee):
                self.assertEqual(self.serve(item).status_code, expected)
        self.authenticate(self.cook)
        self.assertEqual(
            self.client.get(reverse("orders:ready-items")).status_code, 403
        )
        self.authenticate(self.waiter)
        get_user_model().objects.filter(pk=self.waiter.user_id).update(
            is_active=False
        )
        self.assertEqual(self.serve(item).status_code, 401)
        self.assertEqual(
            self.client.get(reverse("orders:ready-items")).status_code, 401
        )
        item.refresh_from_db()
        self.assertEqual(item.preparation_status, PreparationStatus.READY)
