from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish
from apps.orders.models import Order, Payment, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class PaymentAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for username, role in (
            ("manager", EmployeeProfile.Role.ADMIN),
            ("waiter", EmployeeProfile.Role.WAITER),
            ("other_waiter", EmployeeProfile.Role.WAITER),
            ("cook", EmployeeProfile.Role.COOK),
        ):
            user = get_user_model().objects.create_user(username=username)
            profile = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, username, profile)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.shift = Shift.objects.create(opened_by=cls.manager)
        cls.table = Table.objects.create(number=1)
        for waiter in (cls.waiter, cls.other_waiter):
            ShiftEmployee.objects.create(shift=cls.shift, employee=waiter)
        cls.assignment = TableAssignment.objects.create(
            shift=cls.shift, table=cls.table, waiter=cls.waiter,
        )
        cls.dish = Dish.objects.create(name="Суп", price=Decimal("125.10"))

    def setUp(self):
        self.authenticate(self.manager.user)
        response = self.client.post(
            reverse("orders:list"), {"table_id": self.table.pk}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.order = Order.objects.get(pk=response.json()["id"])

    def authenticate(self, user):
        token = RefreshToken.for_user(user).access_token
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {token}"
        )

    def order_url(self, action, item_id=None):
        args = [self.order.pk]
        if item_id is not None:
            args.append(item_id)
        return reverse(f"orders:{action}", args=args)

    def add_item(self, quantity=2):
        response = self.client.post(
            self.order_url("items"),
            {"dish_id": self.dish.pk, "quantity": quantity},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def pay(self, method=Payment.Method.CASH):
        return self.client.post(
            self.order_url("payment"), {"method": method}, format="json"
        )

    def payment_status(self):
        return self.client.get(self.order_url("payment-status"))

    def test_registers_full_payment_at_snapshot_price_and_preserves_audit(self):
        self.add_item()
        Dish.objects.filter(pk=self.dish.pk).update(price="500.00")
        self.assertEqual(self.client.get(self.order_url("payment")).status_code, 404)
        self.assertEqual(self.payment_status().json()["status"], "unpaid")

        before = timezone.now()
        paid = self.pay(Payment.Method.CARD)
        self.assertEqual(paid.status_code, 201)
        self.assertEqual(
            self.client.get(self.order_url("payment")).json(), paid.json()
        )
        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.amount, Decimal("250.20"))
        self.assertEqual(payment.registered_by, self.manager)
        self.assertEqual(payment.method, Payment.Method.CARD)
        self.assertGreaterEqual(payment.paid_at, before)
        self.assertEqual(paid.json()["amount"], "250.20")
        self.assertEqual(paid.json()["registered_by_id"], self.manager.pk)
        self.assertEqual(
            self.payment_status().json(), {"order_id": self.order.pk, "status": "paid"}
        )
        self.assertEqual(self.pay(Payment.Method.QR).status_code, 409)
        self.assertEqual(Payment.objects.count(), 1)

    def test_rejects_unknown_method_and_client_supplied_amount(self):
        self.add_item()
        for payload, field in (
            ({"method": "wire"}, "method"),
            ({"method": "card", "amount": "1.00"}, "amount"),
            ({"method": "cash", "status": "paid"}, "status"),
            ({}, "method"),
        ):
            with self.subTest(payload=payload):
                response = self.client.post(
                    self.order_url("payment"), payload, format="json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())
        self.assertFalse(Payment.objects.exists())

    def test_rejects_empty_order_and_order_with_only_cancelled_items(self):
        self.assertEqual(self.pay().status_code, 409)
        self.add_item()
        self.order.items.update(preparation_status=PreparationStatus.CANCELLED)
        self.assertEqual(self.pay().status_code, 409)
        self.assertFalse(Payment.objects.exists())

    def test_rejects_cancelled_order(self):
        self.add_item()
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.CANCELLED)
        self.assertEqual(self.pay().status_code, 409)
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 409)
        self.assertFalse(Payment.objects.exists())

    def test_legacy_total_excludes_cancelled_items_when_registering_payment(self):
        cancelled_item_id = self.add_item(quantity=1)
        self.add_item(quantity=2)
        self.order.items.filter(pk=cancelled_item_id).update(
            preparation_status=PreparationStatus.CANCELLED,
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.total, Decimal("375.30"))

        payment = self.pay()
        self.assertEqual(payment.status_code, 201)
        self.assertEqual(payment.json()["amount"], "250.20")
        self.order.refresh_from_db()
        self.assertEqual(self.order.total, Decimal("250.20"))

    def test_rejects_order_with_zero_total(self):
        Dish.objects.filter(pk=self.dish.pk).update(price="0.00")
        self.add_item()
        self.assertEqual(self.pay().status_code, 409)
        self.assertFalse(Payment.objects.exists())

    def test_payment_details_and_registration_are_limited_to_active_managers(self):
        self.add_item()
        token = RefreshToken.for_user(self.manager.user).access_token
        for user, expected in (
            (None, 401),
            (self.visitor, 403),
            (self.cook.user, 403),
            (self.waiter.user, 403),
        ):
            with self.subTest(user=user):
                self.client.credentials()
                if user is not None:
                    self.authenticate(user)
                self.assertEqual(self.pay().status_code, expected)
                self.assertEqual(
                    self.client.get(self.order_url("payment")).status_code, expected
                )
        get_user_model().objects.filter(pk=self.manager.user_id).update(is_active=False)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.pay().status_code, 401)
        self.assertFalse(Payment.objects.exists())

    def test_waiters_can_read_only_payment_status_of_their_orders(self):
        self.add_item()
        self.assertEqual(self.pay().status_code, 201)
        self.authenticate(self.waiter.user)
        self.assertEqual(self.payment_status().json()["status"], "paid")
        self.assertEqual(self.client.get(self.order_url("payment")).status_code, 403)

        self.authenticate(self.other_waiter.user)
        self.assertEqual(self.payment_status().status_code, 404)
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 404)

    def test_paid_order_can_go_through_kitchen_and_complete(self):
        item_id = self.add_item()
        self.assertEqual(self.pay(Payment.Method.QR).status_code, 201)
        extra_item = self.client.post(
            self.order_url("items"), {"dish_id": self.dish.pk, "quantity": 1}
        )
        self.assertEqual(extra_item.status_code, 409)
        item_url = self.order_url("item-detail", item_id)
        self.assertEqual(self.client.patch(item_url, {"quantity": 3}).status_code, 409)
        self.assertEqual(self.client.delete(item_url).status_code, 409)
        sent = self.client.post(self.order_url("send-to-kitchen"))
        self.assertEqual(sent.status_code, 200)

        self.authenticate(self.cook.user)
        for action in ("kitchen-start", "kitchen-ready"):
            prepared = self.client.post(reverse(f"orders:{action}", args=[item_id]))
            self.assertEqual(prepared.status_code, 200)
        self.authenticate(self.waiter.user)
        served = self.client.post(self.order_url("serve-item", item_id))
        self.assertEqual(served.status_code, 200)
        response = self.client.post(self.order_url("complete"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], Order.Status.COMPLETED)
        self.assertIsNotNone(response.json()["completed_at"])
        self.assertEqual(response.json()["employee_id"], self.waiter.pk)
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 409)
        self.assertEqual(self.client.patch(item_url, {"quantity": 3}).status_code, 409)

        self.order.refresh_from_db()
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.ended_at, self.order.completed_at)
        self.assertEqual(self.order.total, Decimal("250.20"))
        self.assertEqual(self.order.items.count(), 1)
        self.assertEqual(self.order.payment.amount, self.order.total)
        self.assertEqual(self.client.get(self.order_url("detail")).status_code, 200)
        self.assertEqual(self.payment_status().json()["status"], "paid")
        self.assertEqual(self.client.get(reverse("shifts:my-tables")).json(), [])
        new_order = self.client.post(
            reverse("orders:list"), {"table_id": self.table.pk}
        )
        self.assertEqual(new_order.status_code, 403)

        self.authenticate(self.manager.user)
        workload = self.client.get(reverse("shifts:waiter-workload")).json()
        self.assertEqual([entry["active_table_count"] for entry in workload], [0, 0])
        self.assertEqual(
            self.client.post(
                reverse("shifts:table-assignments"),
                {"table_id": self.table.pk, "waiter_id": self.other_waiter.pk},
            ).status_code,
            201,
        )
        assignments = self.shift.table_assignments.filter(table=self.table)
        self.assertEqual(assignments.count(), 2)
        self.authenticate(self.other_waiter.user)
        self.assertEqual(self.client.get(self.order_url("detail")).status_code, 404)
        self.assertEqual(self.payment_status().status_code, 404)

    def test_completion_rejects_unpaid_or_unserved_order(self):
        self.add_item()
        self.order.items.update(preparation_status=PreparationStatus.SERVED)
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 409)
        self.order.items.update(preparation_status=PreparationStatus.READY)
        self.assertEqual(self.pay().status_code, 201)
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 409)
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.ended_at)

    def test_completion_requires_open_shift(self):
        self.add_item()
        self.order.items.update(preparation_status=PreparationStatus.SERVED)
        self.assertEqual(self.pay().status_code, 201)
        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        response = self.client.post(self.order_url("complete"))
        self.assertEqual(response.status_code, 409)
        self.assertIn("Смена заказа закрыта", response.json()["detail"])

    def test_table_stays_assigned_until_last_active_order_is_completed(self):
        self.add_item()
        self.order.items.update(preparation_status=PreparationStatus.SERVED)
        self.order.items.create(
            dish=self.dish, unit_price=Decimal("0.00"), quantity=1,
            preparation_status=PreparationStatus.CANCELLED,
        )
        self.assertEqual(self.pay().status_code, 201)
        other_order = Order.objects.create(
            shift=self.shift, table=self.table, employee=self.waiter,
        )
        self.assertEqual(self.client.post(self.order_url("complete")).status_code, 200)
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.ended_at)
        workload = self.client.get(reverse("shifts:waiter-workload")).json()
        self.assertEqual(
            [(entry["waiter"]["id"], entry["active_table_count"]) for entry in workload],
            [(self.other_waiter.pk, 0), (self.waiter.pk, 1)],
        )
        tables = self.client.get(reverse("shifts:my-tables")).json()
        self.assertEqual(tables[0]["status"], "occupied")
        self.assertEqual(
            [order["id"] for order in tables[0]["active_orders"]], [other_order.pk]
        )

    def test_database_rejects_nonpositive_amount_and_second_payment(self):
        payment_fields = {
            "order": self.order,
            "registered_by": self.manager,
            "method": Payment.Method.CASH,
        }
        for amount in ("0.00", "-0.01"):
            with self.subTest(amount=amount):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Payment.objects.create(amount=amount, **payment_fields)
        Payment.objects.create(amount=Decimal("1.00"), **payment_fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(amount=Decimal("1.00"), **payment_fields)

    def test_payment_admin_shows_audit_and_blocks_mutation(self):
        self.add_item()
        response = self.pay(Payment.Method.QR)
        self.assertEqual(response.status_code, 201)
        payment_id = response.json()["id"]
        admin = get_user_model().objects.create_superuser(username="site_admin")
        self.client.force_login(admin)
        list_url = reverse("admin:orders_payment_changelist")
        payments = self.client.get(list_url, {"method__exact": Payment.Method.QR})
        self.assertContains(payments, self.manager.user.username)
        rows = payments.context["cl"].result_list
        self.assertEqual([payment.pk for payment in rows], [payment_id])
        detail_url = reverse("admin:orders_payment_change", args=[payment_id])
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        for action in ("add", "change", "delete"):
            args = [] if action == "add" else [payment_id]
            url = reverse(f"admin:orders_payment_{action}", args=args)
            self.assertEqual(self.client.post(url).status_code, 403)


class PaymentConcurrencyTest(TransactionTestCase):
    def test_only_one_concurrent_payment_succeeds(self):
        user = get_user_model().objects.create_user(username="manager")
        manager = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.ADMIN
        )
        shift = Shift.objects.create(opened_by=manager)
        table = Table.objects.create(number=1)
        order = Order.objects.create(
            table=table, shift=shift, employee=manager, total=Decimal("125.10")
        )
        dish = Dish.objects.create(name="Суп", price=Decimal("125.10"))
        order.items.create(dish=dish, quantity=1, unit_price=dish.price)
        url = reverse("orders:payment", args=[order.pk])
        token = RefreshToken.for_user(user).access_token
        barrier = Barrier(2)

        def pay(method):
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                response = client.post(
                    url, {"method": method}, format="json",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                )
                return response.status_code, method
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [
                executor.submit(pay, method)
                for method in (Payment.Method.CASH, Payment.Method.CARD)
            ]
            outcomes = dict(request.result(timeout=15) for request in requests)

        self.assertEqual(set(outcomes), {201, 409})
        payment = Payment.objects.get(order=order)
        self.assertEqual(payment.method, outcomes[201])
        self.assertEqual(payment.amount, Decimal("125.10"))
