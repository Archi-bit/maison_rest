from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class ShiftAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        for username, role in (
            ("owner", EmployeeProfile.Role.OWNER),
            ("manager", EmployeeProfile.Role.ADMIN),
            ("waiter", EmployeeProfile.Role.WAITER),
            ("second_waiter", EmployeeProfile.Role.WAITER),
        ):
            user = get_user_model().objects.create_user(username=username)
            employee = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, username, employee)
        cls.visitor = get_user_model().objects.create_user(username="visitor")
        cls.table = Table.objects.create(number=1)
        cls.second_table = Table.objects.create(number=2)

    def setUp(self):
        self.authenticate(self.manager.user)

    def authenticate(self, user):
        access = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def open_shift(self):
        return self.client.post(reverse("shifts:open"))

    def add_employee(self, employee):
        return self.client.post(
            reverse("shifts:employees"),
            {"employee_id": employee.pk},
            format="json",
        )

    def assign_table(self, table, waiter):
        return self.client.post(
            reverse("shifts:table-assignments"),
            {"table_id": table.pk, "waiter_id": waiter.pk},
            format="json",
        )

    def test_open_shift_records_the_employee_and_time(self):
        response = self.open_shift()

        self.assertEqual(response.status_code, 201)
        shift = Shift.objects.get()
        self.assertEqual(response.json()["id"], shift.pk)
        self.assertEqual(response.json()["opened_by_id"], self.manager.pk)
        self.assertEqual(response.json()["status"], Shift.Status.OPEN)
        self.assertIsNotNone(response.json()["opened_at"])
        self.assertIsNone(response.json()["closed_at"])
        self.assertEqual(shift.opened_by, self.manager)

    def test_second_open_shift_is_rejected(self):
        self.assertEqual(self.open_shift().status_code, 201)
        self.authenticate(self.owner.user)

        self.assertEqual(self.open_shift().status_code, 409)
        self.assertEqual(Shift.objects.count(), 1)

    def test_waiter_can_read_current_shift_instead_of_closed_shift(self):
        closed_at = timezone.now()
        Shift.objects.create(
            opened_by=self.owner,
            opened_at=closed_at,
            closed_at=closed_at,
            status=Shift.Status.CLOSED,
        )
        opened = self.open_shift()
        self.assertEqual(opened.status_code, 201)
        self.authenticate(self.waiter.user)

        response = self.client.get(reverse("shifts:current"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), opened.json())

    def test_current_shift_routes_return_404_when_there_is_no_open_shift(self):
        for name in ("current", "employees", "table-assignments"):
            with self.subTest(route=name):
                response = self.client.get(reverse(f"shifts:{name}"))
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.add_employee(self.waiter).status_code, 404)
        response = self.assign_table(self.table, self.waiter)
        self.assertEqual(response.status_code, 404)

    def test_owner_can_add_employee_and_waiter_can_read_participants(self):
        self.authenticate(self.owner.user)
        self.assertEqual(self.open_shift().status_code, 201)
        added = self.add_employee(self.waiter)

        self.assertEqual(added.status_code, 201)
        participant = ShiftEmployee.objects.get()
        self.assertEqual(added.json()["shift_id"], participant.shift_id)
        self.assertEqual(added.json()["employee"]["id"], self.waiter.pk)
        self.assertIsNotNone(added.json()["added_at"])
        self.authenticate(self.waiter.user)
        response = self.client.get(reverse("shifts:employees"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [added.json()])

    def test_duplicate_employee_is_rejected(self):
        self.open_shift()
        self.assertEqual(self.add_employee(self.waiter).status_code, 201)

        self.assertEqual(self.add_employee(self.waiter).status_code, 409)
        self.assertEqual(ShiftEmployee.objects.count(), 1)

    def test_inactive_employee_cannot_be_added(self):
        self.open_shift()
        self.waiter.user.is_active = False
        self.waiter.user.save(update_fields=["is_active"])

        response = self.add_employee(self.waiter)
        self.assertEqual(response.status_code, 400)
        self.assertIn("employee_id", response.json())
        self.assertFalse(ShiftEmployee.objects.exists())

    def test_assign_table_and_read_responsible_waiter(self):
        self.open_shift()
        self.add_employee(self.waiter)
        assigned = self.assign_table(self.table, self.waiter)

        self.assertEqual(assigned.status_code, 201)
        assignment = TableAssignment.objects.get()
        self.assertEqual(assignment.table, self.table)
        self.assertEqual(assignment.waiter, self.waiter)
        self.assertEqual(assigned.json()["table_number"], self.table.number)
        self.assertEqual(assigned.json()["waiter"]["id"], self.waiter.pk)
        self.assertIsNotNone(assigned.json()["assigned_at"])
        self.authenticate(self.waiter.user)
        response = self.client.get(reverse("shifts:table-assignments"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [assigned.json()])

    def test_one_waiter_can_be_responsible_for_two_tables(self):
        self.open_shift()
        self.add_employee(self.waiter)

        first = self.assign_table(self.table, self.waiter)
        self.assertEqual(first.status_code, 201)
        response = self.assign_table(self.second_table, self.waiter)
        self.assertEqual(response.status_code, 201)
        assignments = TableAssignment.objects.filter(waiter=self.waiter)
        self.assertEqual(assignments.count(), 2)

    def test_waiter_deactivated_after_joining_cannot_be_assigned(self):
        self.open_shift()
        self.add_employee(self.waiter)
        self.waiter.user.is_active = False
        self.waiter.user.save(update_fields=["is_active"])

        response = self.assign_table(self.table, self.waiter)
        self.assertEqual(response.status_code, 400)
        self.assertIn("waiter_id", response.json())
        self.assertFalse(TableAssignment.objects.exists())

    def test_waiter_from_a_previous_shift_cannot_be_assigned(self):
        closed_at = timezone.now()
        previous_shift = Shift.objects.create(
            opened_by=self.owner,
            opened_at=closed_at,
            closed_at=closed_at,
            status=Shift.Status.CLOSED,
        )
        ShiftEmployee.objects.create(
            shift=previous_shift, employee=self.waiter
        )
        self.open_shift()

        response = self.assign_table(self.table, self.waiter)
        self.assertEqual(response.status_code, 400)
        self.assertIn("waiter_id", response.json())
        self.assertFalse(TableAssignment.objects.exists())

    def test_participant_with_a_non_waiter_role_cannot_be_assigned(self):
        self.open_shift()
        self.add_employee(self.owner)

        response = self.assign_table(self.table, self.owner)
        self.assertEqual(response.status_code, 400)
        self.assertIn("waiter_id", response.json())
        self.assertFalse(TableAssignment.objects.exists())

    def test_already_assigned_table_cannot_be_assigned_again(self):
        self.open_shift()
        self.add_employee(self.waiter)
        self.add_employee(self.second_waiter)
        first = self.assign_table(self.table, self.waiter)
        self.assertEqual(first.status_code, 201)

        response = self.assign_table(self.table, self.second_waiter)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(TableAssignment.objects.get().waiter, self.waiter)

    def test_assigning_a_missing_table_returns_validation_error(self):
        self.open_shift()
        self.add_employee(self.waiter)
        response = self.assign_table(Table(pk=2**63 - 1), self.waiter)

        self.assertEqual(response.status_code, 400)
        self.assertIn("table_id", response.json())

    def test_waiter_cannot_manage_shifts(self):
        self.authenticate(self.waiter.user)

        self.assertEqual(self.open_shift().status_code, 403)
        self.assertEqual(self.add_employee(self.waiter).status_code, 403)
        response = self.assign_table(self.table, self.waiter)
        self.assertEqual(response.status_code, 403)

    def test_visitors_and_inactive_staff_cannot_access_shift_routes(self):
        owner = get_user_model().objects.filter(pk=self.owner.user_id)
        owner.update(is_active=False)
        for user, expected_status in (
            (None, 401),
            (self.visitor, 403),
            (self.owner.user, 401),
        ):
            self.client.credentials()
            if user is not None:
                self.authenticate(user)
            for route in ("current", "employees", "table-assignments"):
                with self.subTest(user=user, route=route):
                    response = self.client.get(reverse(f"shifts:{route}"))
                    self.assertEqual(response.status_code, expected_status)
            self.assertEqual(self.open_shift().status_code, expected_status)
