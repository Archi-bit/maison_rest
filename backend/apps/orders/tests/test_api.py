from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish
from apps.orders.models import Order, OrderItem
from apps.reservations.models import Reservation, Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class OrderAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for role in EmployeeProfile.Role:
            user = get_user_model().objects.create_user(username=role.value)
            profile = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, role.value, profile)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.shift = Shift.objects.create(opened_by=cls.owner)
        cls.table = Table.objects.create(number=11)
        cls.other_table = Table.objects.create(number=12)
        ShiftEmployee.objects.create(shift=cls.shift, employee=cls.waiter)
        TableAssignment.objects.create(
            shift=cls.shift, table=cls.table, waiter=cls.waiter
        )
        cls.dish = Dish.objects.create(name="Суп", price=Decimal("125.10"))
        cls.second_dish = Dish.objects.create(
            name="Салат", price=Decimal("23.45")
        )

    def setUp(self):
        self.authenticate(self.admin.user)
        self.list_url = reverse("orders:list")

    def authenticate(self, user):
        access = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def order_url(self, name, order, **kwargs):
        params = {"order_id": order.pk, **kwargs}
        return reverse(f"orders:{name}", kwargs=params)

    def create_order(self, table=None):
        return Order.objects.create(
            table=table or self.table, shift=self.shift, employee=self.admin
        )

    def add_dish(self, order, dish=None, quantity=1, **kwargs):
        payload = {
            "dish_id": (dish or self.dish).pk, "quantity": quantity, **kwargs
        }
        return self.client.post(
            self.order_url("items", order), payload, format="json"
        )

    def assert_total(self, order, expected):
        order.refresh_from_db()
        self.assertEqual(order.total, Decimal(expected))
        response = self.client.get(self.order_url("detail", order))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], expected)

    def test_create_order_uses_current_shift_and_authenticated_employee(self):
        response = self.client.post(
            self.list_url,
            {"table_id": self.table.pk, "comment": "У окна"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        body = response.json()
        self.assertEqual(body["id"], order.pk)
        self.assertEqual(body["number"], order.pk)
        self.assertEqual(body["table_id"], self.table.pk)
        self.assertEqual(body["employee_id"], self.admin.pk)
        self.assertEqual(body["shift_id"], self.shift.pk)
        self.assertEqual(body["comment"], "У окна")
        self.assertEqual(body["status"], Order.Status.NEW)
        self.assertEqual(body["total"], "0.00")
        self.assertIsNotNone(body["created_at"])
        self.assertIsNotNone(body["updated_at"])

    def test_get_list_and_detail(self):
        order = self.create_order()
        self.assertEqual(self.add_dish(order, quantity=2).status_code, 201)

        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["results"][0]["id"], order.pk)
        self.assertEqual(response.json()["results"][0]["total"], "250.20")

        detail = self.client.get(self.order_url("detail", order))
        self.assertEqual(detail.status_code, 200)
        items = detail.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["dish_id"], self.dish.pk)
        self.assertEqual(items[0]["quantity"], 2)

    def test_current_party_can_order_when_next_reservation_has_started(self):
        now = timezone.now()
        next_start = now - timedelta(minutes=5)
        Reservation.objects.create(
            table=self.table, shift=self.shift, status=Reservation.Status.SEATED,
            guest_name="Гости за столом", party_size=2,
            starts_at=now - timedelta(hours=1), ends_at=next_start,
        )
        Reservation.objects.create(
            table=self.table, status=Reservation.Status.CONFIRMED,
            guest_name="Следующие гости", party_size=2,
            starts_at=next_start, ends_at=now + timedelta(hours=1),
        )
        self.authenticate(self.waiter.user)

        response = self.client.post(self.list_url, {"table_id": self.table.pk})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["employee_id"], self.waiter.pk)

    def test_list_filters_and_search(self):
        order = self.create_order()
        completed = Order.objects.create(
            table=self.other_table,
            shift=self.shift,
            employee=self.waiter,
            status=Order.Status.COMPLETED,
        )
        similar_number = int(f"{order.pk}0")
        Order.objects.create(
            pk=similar_number,
            table=self.table,
            shift=self.shift,
            employee=self.admin,
        )
        for filters, expected in (
            ({"status": Order.Status.COMPLETED}, [completed.pk]),
            ({"table_id": self.other_table.pk}, [completed.pk]),
            ({"employee_id": self.waiter.pk}, [completed.pk]),
            ({"search": order.pk}, [order.pk]),
            (
                {"status": Order.Status.COMPLETED, "table_id": self.table.pk},
                [],
            ),
        ):
            with self.subTest(filters=filters):
                response = self.client.get(self.list_url, filters)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    [entry["id"] for entry in response.json()["results"]],
                    expected,
                )

    def test_list_paginates_newest_first(self):
        order_ids = [self.create_order().pk for _ in range(21)]

        first = self.client.get(self.list_url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["count"], 21)
        self.assertIsNone(first.json()["previous"])
        self.assertIsNotNone(first.json()["next"])
        self.assertEqual(
            [entry["id"] for entry in first.json()["results"]],
            order_ids[:0:-1],
        )

        second = self.client.get(self.list_url, {"page": 2})
        self.assertEqual(second.status_code, 200)
        self.assertIsNone(second.json()["next"])
        self.assertIsNotNone(second.json()["previous"])
        self.assertEqual(
            [entry["id"] for entry in second.json()["results"]], order_ids[:1]
        )

    def test_patch_updates_comment_and_timestamp(self):
        order = self.create_order()
        old_timestamp = timezone.now() - timedelta(days=1)
        Order.objects.filter(pk=order.pk).update(updated_at=old_timestamp)
        response = self.client.patch(
            self.order_url("detail", order), {"comment": "Без соли"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["comment"], "Без соли")
        order.refresh_from_db()
        self.assertEqual(order.comment, "Без соли")
        self.assertGreater(order.updated_at, old_timestamp)

    def test_add_dish_stores_price_and_calculates_order_total(self):
        order = self.create_order()

        response = self.add_dish(order, quantity=3, comment="Без лука")
        self.assertEqual(response.status_code, 201)
        item = OrderItem.objects.get(order=order)
        self.assertEqual(item.unit_price, Decimal("125.10"))
        self.assertEqual(item.line_total, Decimal("375.30"))
        self.assertEqual(
            response.json(),
            {
                "id": item.pk,
                "dish_id": self.dish.pk,
                "dish_name": self.dish.name,
                "quantity": 3,
                "unit_price": "125.10",
                "line_total": "375.30",
                "comment": "Без лука",
            },
        )

        second = self.add_dish(order, dish=self.second_dish, quantity=2)
        self.assertEqual(second.status_code, 201)
        self.assert_total(order, "422.20")

    def test_patch_quantity_and_delete_recalculate_total(self):
        order = self.create_order()
        first = self.add_dish(order)
        second = self.add_dish(order, dish=self.second_dish, quantity=2)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        item_url = self.order_url(
            "item-detail", order, item_id=first.json()["id"]
        )
        updated = self.client.patch(item_url, {"quantity": 4}, format="json")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["quantity"], 4)
        self.assertEqual(updated.json()["line_total"], "500.40")
        self.assert_total(order, "547.30")

        self.assertEqual(self.client.delete(item_url).status_code, 204)
        self.assert_total(order, "46.90")
        last_item = self.order_url(
            "item-detail", order, item_id=second.json()["id"]
        )
        self.assertEqual(self.client.delete(last_item).status_code, 204)
        self.assert_total(order, "0.00")
        self.assertFalse(OrderItem.objects.filter(order=order).exists())

    def test_catalog_price_change_does_not_affect_previous_item(self):
        order = self.create_order()
        added = self.add_dish(order, quantity=2)
        self.assertEqual(added.status_code, 201)
        item_url = self.order_url(
            "item-detail", order, item_id=added.json()["id"]
        )
        Dish.objects.filter(pk=self.dish.pk).update(price=Decimal("210.35"))
        self.assert_total(order, "250.20")

        changed = self.client.patch(item_url, {"quantity": 3}, format="json")
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["unit_price"], "125.10")
        self.assert_total(order, "375.30")

        newer = self.add_dish(self.create_order())
        self.assertEqual(newer.status_code, 201)
        self.assertEqual(newer.json()["unit_price"], "210.35")

    def test_invalid_quantities_are_rejected_for_post_and_patch(self):
        order = self.create_order()
        added = self.add_dish(order)
        self.assertEqual(added.status_code, 201)
        item_url = self.order_url(
            "item-detail", order, item_id=added.json()["id"]
        )
        for quantity in (0, -1, 1.5, "много", 2**31):
            with self.subTest(quantity=quantity):
                response = self.add_dish(order, quantity=quantity)
                self.assertEqual(response.status_code, 400)
                self.assertIn("quantity", response.json())
                response = self.client.patch(
                    item_url, {"quantity": quantity}, format="json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("quantity", response.json())
        self.assertEqual(OrderItem.objects.get(order=order).quantity, 1)
        self.assert_total(order, "125.10")

    def test_unavailable_dish_cannot_be_added(self):
        order = self.create_order()
        Dish.objects.filter(pk=self.dish.pk).update(is_available=False)

        response = self.add_dish(order)

        self.assertEqual(response.status_code, 400)
        self.assertIn("dish_id", response.json())
        self.assertFalse(OrderItem.objects.filter(order=order).exists())
        self.assert_total(order, "0.00")

    def test_client_cannot_override_order_or_item_fields(self):
        order = self.create_order()
        detail_url = self.order_url("detail", order)
        for field, value in (
            ("status", Order.Status.COMPLETED),
            ("table_id", self.other_table.pk),
            ("employee_id", self.waiter.pk),
            ("shift_id", self.shift.pk),
            ("total", "1.00"),
            ("number", 123),
        ):
            with self.subTest(field=field):
                response = self.client.patch(
                    detail_url, {"comment": "Подмена", field: value},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)

        created = self.client.post(
            self.list_url, {"table_id": self.table.pk, "total": "1.00"},
            format="json",
        )
        self.assertEqual(created.status_code, 400)
        self.assertEqual(Order.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(order.comment, "")

        response = self.add_dish(order, unit_price="1.00")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(OrderItem.objects.exists())

    def test_final_order_rejects_all_mutations(self):
        order = self.create_order()
        added = self.add_dish(order)
        self.assertEqual(added.status_code, 201)
        item_url = self.order_url(
            "item-detail", order, item_id=added.json()["id"]
        )

        for status in (Order.Status.COMPLETED, Order.Status.CANCELLED):
            with self.subTest(status=status):
                Order.objects.filter(pk=order.pk).update(status=status)
                updated = self.client.patch(
                    self.order_url("detail", order),
                    {"comment": "Изменён"},
                    format="json",
                )
                self.assertEqual(updated.status_code, 409)
                self.assertEqual(self.add_dish(order).status_code, 409)
                changed = self.client.patch(
                    item_url, {"quantity": 2}, format="json"
                )
                self.assertEqual(changed.status_code, 409)
                self.assertEqual(self.client.delete(item_url).status_code, 409)
        self.assertEqual(OrderItem.objects.get(order=order).quantity, 1)
        self.assert_total(order, "125.10")

    def test_open_shift_is_required_for_creation_and_changes(self):
        order = self.create_order()
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        response = self.client.post(
            self.list_url, {"table_id": self.table.pk}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Order.objects.count(), 1)

        Shift.objects.create(opened_by=self.owner)
        detail_url = self.order_url("detail", order)
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        changed = self.client.patch(
            detail_url, {"comment": "Старая смена"}, format="json"
        )
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(self.add_dish(order).status_code, 409)

    def test_waiter_can_manage_orders_at_assigned_table(self):
        admin_order = self.create_order()
        self.authenticate(self.waiter.user)
        response = self.client.post(
            self.list_url, {"table_id": self.table.pk}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["employee_id"], self.waiter.pk)

        detail_url = self.order_url("detail", admin_order)
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        changed = self.client.patch(
            detail_url, {"comment": "Дополнение"}, format="json"
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(self.add_dish(admin_order).status_code, 201)

    def test_order_uses_shift_assignment_and_leaves_guest_cart_separate(self):
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        opened = self.client.post(reverse("shifts:open"))
        self.assertEqual(opened.status_code, 201)
        participant = self.client.post(
            reverse("shifts:employees"),
            {"employee_id": self.waiter.pk},
            format="json",
        )
        self.assertEqual(participant.status_code, 201)
        assignment = self.client.post(
            reverse("shifts:table-assignments"),
            {"table_id": self.table.pk, "waiter_id": self.waiter.pk},
            format="json",
        )
        self.assertEqual(assignment.status_code, 201)

        self.authenticate(self.waiter.user)
        created = self.client.post(
            self.list_url, {"table_id": self.table.pk}, format="json"
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["shift_id"], opened.json()["id"])
        order = Order.objects.get(pk=created.json()["id"])
        self.assertEqual(self.add_dish(order).status_code, 201)

        self.client.credentials()
        cart = self.client.post(reverse("guest-cart"))
        self.assertEqual(cart.status_code, 201)
        headers = {"HTTP_X_CART_TOKEN": cart["X-Cart-Token"]}
        cart_item = self.client.post(
            reverse("cart-items"),
            {"dish_id": self.dish.pk, "quantity": 2},
            format="json",
            **headers,
        )
        self.assertEqual(cart_item.status_code, 201)
        summary = self.client.get(reverse("guest-cart"), **headers)
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(
            summary.json(), {"total_quantity": 2, "total_price": "250.20"}
        )
        order.refresh_from_db()
        self.assertEqual(order.total, Decimal("125.10"))

    def test_waiter_cannot_see_or_modify_another_table_order(self):
        other_order = self.create_order(self.other_table)
        self.authenticate(self.owner.user)
        added = self.add_dish(other_order)
        self.assertEqual(added.status_code, 201)
        self.authenticate(self.waiter.user)

        self.assertEqual(self.client.get(self.list_url).json()["count"], 0)
        detail_url = self.order_url("detail", other_order)
        item_url = self.order_url(
            "item-detail", other_order, item_id=added.json()["id"]
        )
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        changed = self.client.patch(
            detail_url, {"comment": "Чужой заказ"}, format="json"
        )
        self.assertEqual(changed.status_code, 404)
        self.assertEqual(self.add_dish(other_order).status_code, 404)
        changed = self.client.patch(item_url, {"quantity": 2}, format="json")
        self.assertEqual(changed.status_code, 404)
        self.assertEqual(self.client.delete(item_url).status_code, 404)
        created = self.client.post(
            self.list_url, {"table_id": self.other_table.pk}, format="json"
        )
        self.assertEqual(created.status_code, 403)
        self.assertEqual(Order.objects.count(), 1)

    def test_waiter_assignment_matches_the_order_shift(self):
        prior_time = self.shift.opened_at - timedelta(days=1)
        prior_shift = Shift.objects.create(
            opened_by=self.owner,
            status=Shift.Status.CLOSED,
            opened_at=prior_time,
            closed_at=prior_time,
        )
        prior_order = Order.objects.create(
            shift=prior_shift, table=self.table, employee=self.admin
        )
        current_order = self.create_order()
        self.authenticate(self.waiter.user)

        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [entry["id"] for entry in response.json()["results"]],
            [current_order.pk],
        )
        response = self.client.get(self.order_url("detail", prior_order))
        self.assertEqual(response.status_code, 404)

    def test_item_must_belong_to_order_in_url(self):
        first_order = self.create_order()
        second_order = self.create_order()
        added = self.add_dish(first_order)
        self.assertEqual(added.status_code, 201)

        item_url = self.order_url(
            "item-detail", second_order, item_id=added.json()["id"]
        )
        changed = self.client.patch(item_url, {"quantity": 2}, format="json")
        self.assertEqual(changed.status_code, 404)
        self.assertEqual(self.client.delete(item_url).status_code, 404)
        self.assert_total(first_order, "125.10")
        self.assert_total(second_order, "0.00")

    def test_guest_visitor_and_inactive_employee_have_no_access(self):
        order = self.create_order()
        get_user_model().objects.filter(pk=self.waiter.user_id).update(
            is_active=False
        )
        for user, expected in (
            (None, 401), (self.visitor, 403), (self.waiter.user, 401)
        ):
            with self.subTest(user=user):
                self.client.credentials()
                if user is not None:
                    self.authenticate(user)
                self.assertEqual(
                    self.client.get(self.list_url).status_code, expected
                )
                self.assertEqual(self.add_dish(order).status_code, expected)
        self.assertFalse(OrderItem.objects.exists())
