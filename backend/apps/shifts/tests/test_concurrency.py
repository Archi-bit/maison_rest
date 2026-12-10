from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class ShiftConcurrencyTest(TransactionTestCase):
    def setUp(self):
        self.owner = self.create_employee("owner", EmployeeProfile.Role.OWNER)
        self.admin = self.create_employee(
            "manager", EmployeeProfile.Role.ADMIN
        )
        self.waiter = self.create_employee(
            "waiter", EmployeeProfile.Role.WAITER
        )

    def create_employee(self, username, role):
        user = get_user_model().objects.create_user(username=username)
        return EmployeeProfile.objects.create(user=user, role=role)

    def post_concurrently(
        self, route, first_payload=None, second_payload=None,
        *, expected_statuses=(201, 409),
    ):
        barrier = Barrier(2)
        url = reverse(f"shifts:{route}")

        def post(user, payload):
            close_old_connections()
            try:
                access = RefreshToken.for_user(user).access_token
                client = APIClient()
                barrier.wait(timeout=10)
                return client.post(
                    url,
                    payload,
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {access}",
                )
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = (
                executor.submit(post, self.owner.user, first_payload),
                executor.submit(post, self.admin.user, second_payload),
            )
            responses = [future.result(timeout=15) for future in futures]
        self.assertCountEqual(
            [response.status_code for response in responses], expected_statuses
        )
        return next(
            response.json() for response in responses
            if response.status_code == 201
        )

    def test_only_one_concurrent_open_succeeds(self):
        created = self.post_concurrently("open")
        self.assertEqual(Shift.objects.count(), 1)
        shift = Shift.objects.get()
        self.assertEqual(shift.opened_by_id, created["opened_by_id"])

    def test_only_one_concurrent_add_of_the_same_employee_succeeds(self):
        shift = Shift.objects.create(opened_by=self.owner)
        payload = {"employee_id": self.waiter.pk}

        self.post_concurrently("employees", payload, payload)
        participant = ShiftEmployee.objects.get(shift=shift)
        self.assertEqual(participant.employee, self.waiter)

    def test_only_one_concurrent_assignment_for_the_same_table_succeeds(self):
        shift = Shift.objects.create(opened_by=self.owner)
        second_waiter = self.create_employee(
            "waiter2", EmployeeProfile.Role.WAITER
        )
        ShiftEmployee.objects.create(shift=shift, employee=self.waiter)
        ShiftEmployee.objects.create(shift=shift, employee=second_waiter)
        table = Table.objects.create(number=1)

        created = self.post_concurrently(
            "table-assignments",
            {"table_id": table.pk, "waiter_id": self.waiter.pk},
            {"table_id": table.pk, "waiter_id": second_waiter.pk},
        )
        assignment = TableAssignment.objects.get(shift=shift, table=table)
        self.assertEqual(assignment.waiter_id, created["waiter"]["id"])

    def test_concurrent_automatic_assignments_create_one_record(self):
        shift = Shift.objects.create(opened_by=self.owner)
        ShiftEmployee.objects.create(shift=shift, employee=self.waiter)
        table = Table.objects.create(number=1)
        payload = {"table_id": table.pk}

        created = self.post_concurrently(
            "table-assignment-auto", payload, payload
        )

        assignment = TableAssignment.objects.get(shift=shift, table=table)
        self.assertEqual(assignment.pk, created["id"])
        self.assertEqual(assignment.waiter_id, self.waiter.pk)

    def test_concurrent_automatic_assignments_balance_different_tables(self):
        shift = Shift.objects.create(opened_by=self.owner)
        second_waiter = self.create_employee(
            "waiter2", EmployeeProfile.Role.WAITER
        )
        ShiftEmployee.objects.create(shift=shift, employee=self.waiter)
        ShiftEmployee.objects.create(shift=shift, employee=second_waiter)
        first_table = Table.objects.create(number=1)
        second_table = Table.objects.create(number=2)

        self.post_concurrently(
            "table-assignment-auto",
            {"table_id": first_table.pk},
            {"table_id": second_table.pk},
            expected_statuses=(201, 201),
        )

        self.assertCountEqual(
            shift.table_assignments.values_list("waiter_id", flat=True),
            [self.waiter.pk, second_waiter.pk],
        )
