from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish, KitchenStation
from apps.orders.models import Order, OrderItem, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class KitchenAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for role in EmployeeProfile.Role:
            user = get_user_model().objects.create_user(username=role.value)
            profile = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, role.value, profile)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.shift = Shift.objects.create(opened_by=cls.owner)
        cls.table = Table.objects.create(number=12)
        cls.other_table = Table.objects.create(number=13)
        ShiftEmployee.objects.create(shift=cls.shift, employee=cls.waiter)
        TableAssignment.objects.create(
            shift=cls.shift, table=cls.table, waiter=cls.waiter
        )
        cls.soup = Dish.objects.create(
            name="Суп", price=Decimal("125.10"),
            kitchen_station=KitchenStation.HOT,
        )
        cls.salad = Dish.objects.create(
            name="Салат", price=Decimal("23.45"),
            kitchen_station=KitchenStation.COLD,
        )

    def setUp(self):
        self.authenticate(self.admin.user)
        self.queue_url = reverse("orders:kitchen-queue")

    def authenticate(self, user):
        access = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def create_order(self, *, table=None, shift=None, **fields):
        return Order.objects.create(
            table=table or self.table, shift=shift or self.shift,
            employee=self.admin, **fields,
        )

    def add_item(self, order, dish=None, quantity=1, **fields):
        dish = dish or self.soup
        return order.items.create(
            dish=dish, quantity=quantity, unit_price=dish.price, **fields,
        )

    def send_order(self, order):
        return self.client.post(
            reverse("orders:send-to-kitchen", args=[order.pk])
        )

    def item_url(self, route, item):
        return reverse(f"orders:kitchen-{route}", args=[item.pk])

    def order_status(self, order):
        order.refresh_from_db()
        return order.status

    def queue_ids(self, **filters):
        response = self.client.get(self.queue_url, filters)
        self.assertEqual(response.status_code, 200)
        return [item["id"] for item in response.json()]

    def test_send_order_exposes_item_without_private_order_details(self):
        order = self.create_order(comment="Комментарий только для заказа")
        item = self.add_item(order, quantity=2, comment="Без лука")
        self.assertEqual(self.queue_ids(), [])

        response = self.send_order(order)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], Order.Status.ACCEPTED)
        self.assertIsNotNone(body["sent_to_kitchen_at"])
        self.assertEqual(body["items"][0]["id"], item.pk)
        self.assertEqual(
            body["items"][0]["preparation_status"], PreparationStatus.PENDING
        )

        self.authenticate(self.cook.user)
        queue = self.client.get(self.queue_url)
        self.assertEqual(queue.status_code, 200)
        self.assertEqual(len(queue.json()), 1)
        queued = queue.json()[0]
        self.assertEqual(
            queued,
            {
                "id": item.pk,
                "order_number": order.number,
                "table_number": self.table.number,
                "dish_name": self.soup.name,
                "quantity": 2,
                "comment": "Без лука",
                "station": KitchenStation.HOT,
                "preparation_status": PreparationStatus.PENDING,
                "queued_at": body["items"][0]["queued_at"],
                "cooking_started_at": None,
                "cooking_finished_at": None,
            },
        )
        self.assertIsNotNone(queued["queued_at"])
        detail = self.client.get(self.item_url("item", item))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), queued)

    def test_queue_filters_by_station_and_preparation_status(self):
        order = self.create_order()
        soup = self.add_item(order)
        salad = self.add_item(order, self.salad)
        self.assertEqual(self.send_order(order).status_code, 200)
        self.assertEqual(
            self.client.post(self.item_url("start", soup)).status_code, 200
        )

        self.authenticate(self.cook.user)
        self.assertEqual(self.queue_ids(station=KitchenStation.HOT), [soup.pk])
        self.assertEqual(
            self.queue_ids(station=KitchenStation.COLD), [salad.pk]
        )
        self.assertEqual(
            self.queue_ids(status=PreparationStatus.PENDING), [salad.pk]
        )
        self.assertEqual(
            self.queue_ids(status=PreparationStatus.COOKING), [soup.pk]
        )
        self.assertEqual(
            self.queue_ids(
                station=KitchenStation.COLD, status=PreparationStatus.COOKING
            ),
            [],
        )
        for field in ("station", "status"):
            with self.subTest(field=field):
                response = self.client.get(self.queue_url, {field: "unknown"})
                self.assertEqual(response.status_code, 400)

    def test_queue_is_sorted_by_arrival_time_then_item_id(self):
        first_order = self.create_order()
        second_order = self.create_order()
        first_item = self.add_item(first_order)
        second_item = self.add_item(second_order)
        third_item = self.add_item(second_order, self.salad)
        self.assertEqual(self.send_order(first_order).status_code, 200)
        self.assertEqual(self.send_order(second_order).status_code, 200)
        now = timezone.now()
        second_order.items.update(queued_at=now - timedelta(seconds=1))
        first_order.items.update(queued_at=now)

        self.assertEqual(
            self.queue_ids(), [second_item.pk, third_item.pk, first_item.pk]
        )

    def test_cook_prepares_items_independently_and_order_waits_for_all(self):
        order = self.create_order()
        soup = self.add_item(order)
        salad = self.add_item(order, self.salad)
        self.assertEqual(self.send_order(order).status_code, 200)
        self.authenticate(self.cook.user)

        started = self.client.post(self.item_url("start", soup))
        self.assertEqual(started.status_code, 200)
        self.assertEqual(
            started.json()["preparation_status"], PreparationStatus.COOKING
        )
        self.assertIsNotNone(started.json()["cooking_started_at"])
        self.assertIsNone(started.json()["cooking_finished_at"])
        self.assertEqual(self.order_status(order), Order.Status.PREPARING)
        self.assertEqual(
            self.queue_ids(status=PreparationStatus.PENDING), [salad.pk]
        )

        ready = self.client.post(self.item_url("ready", soup))
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(
            ready.json()["preparation_status"], PreparationStatus.READY
        )
        self.assertIsNotNone(ready.json()["cooking_finished_at"])
        self.assertEqual(
            ready.json()["cooking_started_at"],
            started.json()["cooking_started_at"],
        )
        self.assertEqual(self.order_status(order), Order.Status.PREPARING)

        self.assertEqual(
            self.client.post(self.item_url("start", salad)).status_code, 200
        )
        self.assertEqual(
            self.client.post(self.item_url("ready", salad)).status_code, 200
        )
        self.assertEqual(self.order_status(order), Order.Status.READY)
        self.assertEqual(self.queue_ids(status=PreparationStatus.PENDING), [])

    def test_kitchen_rejects_invalid_transitions_and_draft_items(self):
        order = self.create_order()
        item = self.add_item(order)
        self.assertEqual(
            self.client.get(self.item_url("item", item)).status_code, 404
        )
        self.assertEqual(
            self.client.post(self.item_url("start", item)).status_code, 404
        )
        self.assertEqual(self.send_order(order).status_code, 200)
        for route, expected_status in (
            ("ready", 409), ("start", 200), ("start", 409),
            ("ready", 200), ("ready", 409), ("start", 409),
        ):
            with self.subTest(route=route, expected_status=expected_status):
                response = self.client.post(self.item_url(route, item))
                self.assertEqual(response.status_code, expected_status)

    def test_dispatch_twice_keeps_existing_item_and_arrival_time(self):
        order = self.create_order()
        item = self.add_item(order)
        response = self.send_order(order)
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        original_queued_at = item.queued_at
        self.assertIsNotNone(original_queued_at)
        self.assertEqual(
            self.client.post(self.item_url("start", item)).status_code, 200
        )

        repeated = self.send_order(order)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(
            repeated.json()["sent_to_kitchen_at"],
            response.json()["sent_to_kitchen_at"],
        )
        item.refresh_from_db()
        self.assertEqual(item.queued_at, original_queued_at)
        self.assertEqual(item.preparation_status, PreparationStatus.COOKING)
        self.assertEqual(self.queue_ids(), [item.pk])
        self.assertEqual(order.items.count(), 1)

    def test_additional_item_requires_dispatch_and_delays_readiness(self):
        order = self.create_order()
        first_item = self.add_item(order)
        self.assertEqual(self.send_order(order).status_code, 200)
        for route in ("start", "ready"):
            response = self.client.post(self.item_url(route, first_item))
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.order_status(order), Order.Status.READY)

        added = self.client.post(
            reverse("orders:items", args=[order.pk]),
            {"dish_id": self.salad.pk, "quantity": 1}, format="json",
        )
        self.assertEqual(added.status_code, 201)
        second_item_id = added.json()["id"]
        self.assertEqual(self.order_status(order), Order.Status.PREPARING)
        self.assertEqual(self.queue_ids(), [first_item.pk])
        self.assertEqual(self.send_order(order).status_code, 200)
        self.assertEqual(
            self.queue_ids(status=PreparationStatus.PENDING), [second_item_id]
        )

    def test_order_item_mutations_are_locked_after_cooking_starts(self):
        order = self.create_order()
        item = self.add_item(order)
        self.assertEqual(self.send_order(order).status_code, 200)
        order_item_url = reverse(
            "orders:item-detail", args=[order.pk, item.pk]
        )
        response = self.client.patch(
            order_item_url, {"preparation_status": "served"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.patch(
            order_item_url, {"quantity": 3}, format="json"
        )
        self.assertEqual(response.status_code, 200)

        for route in ("start", "ready"):
            response = self.client.post(self.item_url(route, item))
            self.assertEqual(response.status_code, 200)
            response = self.client.patch(
                order_item_url, {"quantity": 4}, format="json"
            )
            self.assertEqual(response.status_code, 409)
            response = self.client.delete(order_item_url)
            self.assertEqual(response.status_code, 409)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 3)

    def test_queue_excludes_terminal_items_and_inactive_orders(self):
        order = self.create_order()
        pending = self.add_item(order)
        served = self.add_item(order)
        cancelled = self.add_item(order)
        self.assertEqual(self.send_order(order).status_code, 200)
        for route in ("start", "ready"):
            response = self.client.post(self.item_url(route, served))
            self.assertEqual(response.status_code, 200)
        OrderItem.objects.filter(pk=served.pk).update(
            preparation_status=PreparationStatus.SERVED
        )
        OrderItem.objects.filter(pk=cancelled.pk).update(
            preparation_status=PreparationStatus.CANCELLED
        )
        self.assertEqual(self.queue_ids(), [pending.pk])

        for final_status in (
            Order.Status.SERVED, Order.Status.COMPLETED, Order.Status.CANCELLED
        ):
            with self.subTest(status=final_status):
                Order.objects.filter(pk=order.pk).update(status=final_status)
                self.assertEqual(self.queue_ids(), [])
                response = self.client.get(self.item_url("item", pending))
                self.assertEqual(response.status_code, 404)

        Order.objects.filter(pk=order.pk).update(status=Order.Status.ACCEPTED)
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        self.assertEqual(self.queue_ids(), [])

    def test_dispatch_requires_items_and_an_active_order(self):
        order = self.create_order()
        self.assertEqual(self.send_order(order).status_code, 409)
        self.add_item(order)

        Order.objects.filter(pk=order.pk).update(status=Order.Status.COMPLETED)
        self.assertEqual(self.send_order(order).status_code, 409)
        Order.objects.filter(pk=order.pk).update(status=Order.Status.NEW)
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        self.assertEqual(self.send_order(order).status_code, 409)

    def test_waiter_sends_and_reads_own_order_but_cannot_manage_kitchen(self):
        order = self.create_order()
        item = self.add_item(order)
        other_order = self.create_order(table=self.other_table)
        self.add_item(other_order)

        self.authenticate(self.waiter.user)
        self.assertEqual(self.send_order(order).status_code, 200)
        self.assertEqual(self.send_order(other_order).status_code, 404)
        self.assertEqual(self.client.get(self.queue_url).status_code, 403)
        self.assertEqual(
            self.client.get(self.item_url("item", item)).status_code, 403
        )
        self.assertEqual(
            self.client.post(self.item_url("start", item)).status_code, 403
        )
        self.assertEqual(
            self.client.post(self.item_url("ready", item)).status_code, 403
        )

        self.authenticate(self.owner.user)
        self.assertEqual(
            self.client.post(self.item_url("start", item)).status_code, 200
        )
        self.authenticate(self.waiter.user)
        response = self.client.get(reverse("orders:detail", args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["items"][0]["preparation_status"],
            PreparationStatus.COOKING,
        )

    def test_cook_cannot_access_order_api_and_visitor_cannot_use_queue(self):
        order = self.create_order()
        item = self.add_item(order)
        self.assertEqual(self.send_order(order).status_code, 200)
        self.authenticate(self.cook.user)
        self.assertEqual(self.queue_ids(), [item.pk])
        self.assertEqual(
            self.client.get(reverse("orders:list")).status_code, 403
        )
        response = self.client.get(reverse("orders:detail", args=[order.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.send_order(order).status_code, 403)

        self.client.credentials()
        for client_user, expected_status in ((None, 401), (self.visitor, 403)):
            if client_user is not None:
                self.authenticate(client_user)
            with self.subTest(user=client_user):
                response = self.client.get(self.queue_url)
                self.assertEqual(response.status_code, expected_status)
                response = self.client.post(self.item_url("start", item))
                self.assertEqual(response.status_code, expected_status)

        self.authenticate(self.cook.user)
        get_user_model().objects.filter(pk=self.cook.user.pk).update(
            is_active=False
        )
        self.assertEqual(self.client.get(self.queue_url).status_code, 401)
        self.assertEqual(
            self.client.post(self.item_url("start", item)).status_code, 401
        )

    def test_cook_can_sign_in_through_staff_login(self):
        password = "Kitchen-Login-Test-48"
        self.cook.user.set_password(password)
        self.cook.user.save(update_fields=["password"])
        self.client.credentials()

        login = self.client.post(
            reverse("staff:login"),
            {"username": self.cook.user.username, "password": password},
            format="json",
        )

        self.assertEqual(login.status_code, 200)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}"
        )
        self.assertEqual(self.queue_ids(), [])
