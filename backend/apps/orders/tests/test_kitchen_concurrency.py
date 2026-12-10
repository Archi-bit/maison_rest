from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish, KitchenStation
from apps.orders.models import Order, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, TableAssignment
from apps.staff.models import EmployeeProfile


class KitchenConcurrencyTest(TransactionTestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="manager")
        manager = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.ADMIN
        )
        shift = Shift.objects.create(opened_by=manager)
        table = Table.objects.create(number=1)
        self.order = Order.objects.create(
            table=table, shift=shift, employee=manager
        )
        dish = Dish.objects.create(
            name="Суп", price=Decimal("125.10"),
            kitchen_station=KitchenStation.HOT,
        )
        self.item = self.order.items.create(
            dish=dish, quantity=1, unit_price=dish.price
        )
        access = RefreshToken.for_user(user).access_token
        self.credentials = {"HTTP_AUTHORIZATION": f"Bearer {access}"}
        self.dispatch_url = reverse(
            "orders:send-to-kitchen", args=[self.order.pk]
        )

    def post_concurrently(self, url):
        barrier = Barrier(2)

        def post():
            close_old_connections()
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                response = client.post(url, **self.credentials)
                return response.status_code, response.json()
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = (executor.submit(post), executor.submit(post))
            return [request.result(timeout=15) for request in requests]

    def test_concurrent_dispatches_keep_one_queue_item_and_timestamp(self):
        responses = self.post_concurrently(self.dispatch_url)
        self.assertEqual([code for code, _ in responses], [200, 200])
        queued_at_values = set()
        for _, order in responses:
            items = order["items"]
            self.assertEqual([item["id"] for item in items], [self.item.pk])
            queued_at_values.add(items[0]["queued_at"])
        self.assertEqual(len(queued_at_values), 1)
        self.assertNotIn(None, queued_at_values)

        queue_url = reverse("orders:kitchen-queue")
        response = APIClient().get(queue_url, **self.credentials)
        self.assertEqual(response.status_code, 200)
        items = response.json()
        self.assertEqual([item["id"] for item in items], [self.item.pk])

    def test_only_one_concurrent_start_changes_item_status(self):
        client = APIClient()
        response = client.post(self.dispatch_url, **self.credentials)
        self.assertEqual(response.status_code, 200)
        start_url = reverse("orders:kitchen-start", args=[self.item.pk])

        responses = self.post_concurrently(start_url)
        self.assertCountEqual([code for code, _ in responses], [200, 409])
        self.item.refresh_from_db()
        self.assertEqual(
            self.item.preparation_status, PreparationStatus.COOKING
        )
        self.assertIsNotNone(self.item.cooking_started_at)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PREPARING)

    def test_only_one_concurrent_serve_updates_the_item(self):
        client = APIClient()
        self.assertEqual(
            client.post(self.dispatch_url, **self.credentials).status_code, 200
        )
        for route in ("kitchen-start", "kitchen-ready"):
            response = client.post(
                reverse(f"orders:{route}", args=[self.item.pk]),
                **self.credentials,
            )
            self.assertEqual(response.status_code, 200)

        user = get_user_model().objects.create_user(username="waiter")
        waiter = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.WAITER
        )
        TableAssignment.objects.create(
            shift=self.order.shift, table=self.order.table, waiter=waiter
        )
        access = RefreshToken.for_user(user).access_token
        self.credentials = {"HTTP_AUTHORIZATION": f"Bearer {access}"}
        url = reverse("orders:serve-item", args=[self.order.pk, self.item.pk])

        responses = self.post_concurrently(url)

        self.assertCountEqual([code for code, _ in responses], [200, 409])
        self.item.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.item.preparation_status, PreparationStatus.SERVED)
        self.assertIsNotNone(self.item.served_at)
        self.assertEqual(self.order.status, Order.Status.SERVED)
