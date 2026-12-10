from datetime import timedelta
from decimal import Decimal
from itertools import count

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish
from apps.orders.models import Order, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class TableServiceAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for username, role in (
            ("manager", EmployeeProfile.Role.ADMIN),
            ("first_waiter", EmployeeProfile.Role.WAITER),
            ("second_waiter", EmployeeProfile.Role.WAITER),
            ("third_waiter", EmployeeProfile.Role.WAITER),
            ("absent_waiter", EmployeeProfile.Role.WAITER),
            ("cook", EmployeeProfile.Role.COOK),
        ):
            user = get_user_model().objects.create_user(username=username)
            employee = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, username, employee)

        cls.shift = Shift.objects.create(opened_by=cls.manager)
        # Порядок добавления в смену отличается от порядка ID.
        for employee in (
            cls.third_waiter, cls.second_waiter, cls.first_waiter, cls.cook
        ):
            ShiftEmployee.objects.create(shift=cls.shift, employee=employee)

        cls.table = Table.objects.create(number=1, capacity=4)
        cls.other_table = Table.objects.create(number=2)
        cls.dish = Dish.objects.create(name="Суп", price=Decimal("125.10"))

    def setUp(self):
        self.authenticate(self.manager)

    def authenticate(self, employee):
        access = RefreshToken.for_user(employee.user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def assign_automatically(self, table_id):
        return self.client.post(
            reverse("shifts:table-assignment-auto"),
            {"table_id": table_id},
            format="json",
        )

    def assign_table(self, table, waiter, *, shift=None):
        return TableAssignment.objects.create(
            shift=shift or self.shift, table=table, waiter=waiter
        )

    def transfer(self, table, waiter):
        return self.client.patch(
            reverse("shifts:table-assignment-detail", args=[table.pk]),
            {"waiter_id": waiter.pk},
            format="json",
        )

    def workload(self):
        response = self.client.get(reverse("shifts:waiter-workload"))
        self.assertEqual(response.status_code, 200, response.data)
        return [
            (entry["waiter"]["id"], entry["active_table_count"])
            for entry in response.json()
        ]

    def historical_shift(self):
        closed_at = self.shift.opened_at - timedelta(hours=1)
        return Shift.objects.create(
            opened_by=self.manager,
            opened_at=closed_at - timedelta(hours=1),
            closed_at=closed_at,
            status=Shift.Status.CLOSED,
        )

    def create_order(self, table, order_status, *, shift=None):
        return Order.objects.create(
            table=table,
            shift=shift or self.shift,
            employee=self.first_waiter,
            status=order_status,
        )

    def deactivate(self, employee):
        get_user_model().objects.filter(pk=employee.user_id).update(
            is_active=False
        )

    def test_automatic_assignment_selects_least_loaded_current_waiter(self):
        previous_shift = self.historical_shift()
        table_numbers = count(10)
        for waiter, current_count, historical_count in (
            (self.first_waiter, 4, 0),
            (self.second_waiter, 2, 3),
            (self.third_waiter, 3, 0),
        ):
            for index in range(current_count + historical_count):
                table = Table.objects.create(number=next(table_numbers))
                shift = self.shift if index < current_count else previous_shift
                self.assign_table(table, waiter, shift=shift)

        response = self.assign_automatically(self.table.pk)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            response.json()["waiter"]["id"], self.second_waiter.pk
        )
        assignment = self.shift.table_assignments.get(table=self.table)
        self.assertEqual(assignment.waiter_id, self.second_waiter.pk)

    def test_automatic_assignment_uses_profile_id_to_break_ties(self):
        response = self.assign_automatically(self.table.pk)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.json()["waiter"]["id"], self.first_waiter.pk)
        repeated = self.assign_automatically(self.table.pk)
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(TableAssignment.objects.count(), 1)

    def test_automatic_assignment_excludes_inactive_and_absent_waiters(self):
        self.deactivate(self.first_waiter)
        self.assign_table(self.other_table, self.second_waiter)
        previous_shift = self.historical_shift()
        ShiftEmployee.objects.create(
            shift=previous_shift, employee=self.absent_waiter
        )

        response = self.assign_automatically(self.table.pk)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.json()["waiter"]["id"], self.third_waiter.pk)
        self.assertEqual(
            self.workload(),
            [(self.second_waiter.pk, 1), (self.third_waiter.pk, 1)],
        )

    def test_automatic_assignment_reports_no_available_waiter(self):
        for waiter in (
            self.first_waiter, self.second_waiter, self.third_waiter
        ):
            self.deactivate(waiter)

        response = self.assign_automatically(self.table.pk)

        self.assertEqual(response.status_code, 409, response.data)
        self.assertTrue(response.json()["detail"])
        self.assertFalse(TableAssignment.objects.exists())

    def test_automatic_assignment_requires_existing_table_and_open_shift(self):
        missing = self.assign_automatically(self.other_table.pk + 1)
        self.assertEqual(missing.status_code, 400, missing.data)
        self.assertIn("table_id", missing.json())

        Shift.objects.filter(pk=self.shift.pk).update(
            status=Shift.Status.CLOSED, closed_at=timezone.now()
        )
        response = self.assign_automatically(self.table.pk)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TableAssignment.objects.exists())

    def test_my_tables_shows_own_active_orders_and_ready_count(self):
        self.assign_table(self.table, self.first_waiter)
        self.assign_table(self.other_table, self.second_waiter)
        previous_shift = self.historical_shift()
        self.assign_table(
            self.other_table, self.first_waiter, shift=previous_shift
        )
        preparing = self.create_order(self.table, Order.Status.PREPARING)
        served = self.create_order(self.table, Order.Status.SERVED)
        completed = self.create_order(self.table, Order.Status.COMPLETED)
        self.create_order(self.table, Order.Status.CANCELLED)
        self.create_order(self.table, Order.Status.READY, shift=previous_shift)
        self.create_order(self.other_table, Order.Status.READY)

        for order, preparation_status, quantity in (
            (preparing, PreparationStatus.READY, 3),
            (preparing, PreparationStatus.COOKING, 1),
            (completed, PreparationStatus.READY, 2),
        ):
            order.items.create(
                dish=self.dish,
                quantity=quantity,
                unit_price=self.dish.price,
                preparation_status=preparation_status,
            )

        self.authenticate(self.first_waiter)
        response = self.client.get(reverse("shifts:my-tables"))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.json()), 1)
        table = response.json()[0]
        self.assertEqual(table["table_id"], self.table.pk)
        self.assertEqual(table["table_number"], self.table.number)
        self.assertEqual(table["capacity"], 4)
        self.assertEqual(table["status"], "occupied")
        self.assertEqual(table["ready_item_count"], 1)
        orders = {order["id"]: order for order in table["active_orders"]}
        self.assertEqual(set(orders), {preparing.pk, served.pk})
        preparing_order = orders[preparing.pk]
        self.assertEqual(preparing_order["status"], Order.Status.PREPARING)
        self.assertCountEqual(
            [item["preparation_status"] for item in preparing_order["items"]],
            [PreparationStatus.READY, PreparationStatus.COOKING],
        )

    def test_waiter_sees_only_own_assignments_and_cannot_manage_them(self):
        self.assign_table(self.table, self.first_waiter)
        self.assign_table(self.other_table, self.second_waiter)

        self.authenticate(self.first_waiter)
        response = self.client.get(reverse("shifts:table-assignments"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            [row["table_id"] for row in response.json()], [self.table.pk]
        )
        automatic = self.assign_automatically(self.table.pk)
        transfer = self.transfer(self.other_table, self.first_waiter)
        workload = self.client.get(reverse("shifts:waiter-workload"))
        self.assertEqual(automatic.status_code, 403)
        self.assertEqual(transfer.status_code, 403)
        self.assertEqual(workload.status_code, 403)

        self.authenticate(self.third_waiter)
        response = self.client.get(reverse("shifts:my-tables"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json(), [])

    def test_manager_sees_all_assignments_and_unconfigured_capacity(self):
        self.assign_table(self.table, self.first_waiter)
        self.assign_table(self.other_table, self.second_waiter)

        response = self.client.get(reverse("shifts:my-tables"))

        self.assertEqual(response.status_code, 200, response.data)
        tables = {row["table_id"]: row for row in response.json()}
        self.assertEqual(set(tables), {self.table.pk, self.other_table.pk})
        self.assertEqual(tables[self.table.pk]["capacity"], 4)
        other_table = tables[self.other_table.pk]
        self.assertIsNone(other_table["capacity"])
        self.assertEqual(other_table["status"], "assigned")
        self.assertEqual(other_table["active_orders"], [])
        self.assertEqual(other_table["ready_item_count"], 0)

    def test_transfer_reuses_assignment_and_updates_both_workloads(self):
        assignment = self.assign_table(self.table, self.first_waiter)
        self.assertEqual(
            self.workload(),
            [
                (self.second_waiter.pk, 0), (self.third_waiter.pk, 0),
                (self.first_waiter.pk, 1),
            ],
        )

        response = self.transfer(self.table, self.second_waiter)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json()["id"], assignment.pk)
        self.assertEqual(
            response.json()["waiter"]["id"], self.second_waiter.pk
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.waiter_id, self.second_waiter.pk)
        self.assertEqual(TableAssignment.objects.count(), 1)
        self.assertEqual(
            self.workload(),
            [
                (self.first_waiter.pk, 0), (self.third_waiter.pk, 0),
                (self.second_waiter.pk, 1),
            ],
        )

    def test_transfer_updates_current_active_orders_and_preserves_items(self):
        self.assign_table(self.table, self.first_waiter)
        active = [
            self.create_order(self.table, Order.Status.READY),
            self.create_order(self.table, Order.Status.SERVED),
        ]
        unaffected = [
            self.create_order(self.table, Order.Status.COMPLETED),
            self.create_order(self.table, Order.Status.CANCELLED),
            self.create_order(self.other_table, Order.Status.READY),
            self.create_order(
                self.table, Order.Status.READY, shift=self.historical_shift()
            ),
        ]
        item = active[0].items.create(
            dish=self.dish,
            quantity=2,
            unit_price=self.dish.price,
            preparation_status=PreparationStatus.READY,
            cooking_finished_at=timezone.now(),
        )

        response = self.transfer(self.table, self.second_waiter)

        self.assertEqual(response.status_code, 200, response.data)
        for order in active:
            self.assertTrue(Order.objects.filter(
                pk=order.pk, employee=self.second_waiter, status=order.status
            ).exists())
        for order in unaffected:
            self.assertTrue(Order.objects.filter(
                pk=order.pk, employee=self.first_waiter, status=order.status
            ).exists())
        stored_item = active[0].items.get()
        self.assertEqual(stored_item.pk, item.pk)
        self.assertEqual(stored_item.quantity, 2)
        self.assertEqual(
            stored_item.preparation_status, PreparationStatus.READY
        )
        self.assertEqual(
            stored_item.cooking_finished_at, item.cooking_finished_at
        )

        detail_url = reverse("orders:detail", args=[active[0].pk])
        self.authenticate(self.first_waiter)
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.authenticate(self.second_waiter)
        self.assertEqual(self.client.get(detail_url).status_code, 200)

    def test_transfer_rejects_invalid_waiters_and_assignments(self):
        self.deactivate(self.second_waiter)
        assignment = self.assign_table(self.table, self.first_waiter)
        for waiter in (self.second_waiter, self.absent_waiter, self.cook):
            with self.subTest(waiter=waiter.pk):
                response = self.transfer(self.table, waiter)
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("waiter_id", response.json())
        duplicate = self.transfer(self.table, self.first_waiter)
        missing = self.transfer(self.other_table, self.third_waiter)
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(missing.status_code, 404)
        assignment.refresh_from_db()
        self.assertEqual(assignment.waiter_id, self.first_waiter.pk)

    def test_my_tables_rejects_cooks_unauthenticated_and_inactive_users(self):
        url = reverse("shifts:my-tables")
        self.client.credentials()
        self.assertEqual(self.client.get(url).status_code, 401)
        self.authenticate(self.cook)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.authenticate(self.first_waiter)
        self.deactivate(self.first_waiter)
        self.assertEqual(self.client.get(url).status_code, 401)
