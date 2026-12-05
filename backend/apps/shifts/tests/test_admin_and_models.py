from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.reservations.models import Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class ShiftModelTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = get_user_model().objects.create_user(username="owner")
        cls.owner = EmployeeProfile.objects.create(
            user=owner, role=EmployeeProfile.Role.OWNER
        )
        user = get_user_model().objects.create_user(username="waiter")
        cls.waiter = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.WAITER
        )
        cls.shift = Shift.objects.create(opened_by=cls.owner)
        cls.table = Table.objects.create(number=1)

    def test_database_rejects_second_open_shift(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shift.objects.create(opened_by=self.owner)

    def test_database_rejects_inconsistent_shift_timestamps(self):
        shift = Shift.objects.filter(pk=self.shift.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            shift.update(status=Shift.Status.CLOSED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            shift.update(closed_at=timezone.now())

    def test_database_rejects_duplicate_employee_and_table_in_one_shift(self):
        ShiftEmployee.objects.create(shift=self.shift, employee=self.waiter)
        TableAssignment.objects.create(
            shift=self.shift, table=self.table, waiter=self.waiter
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            ShiftEmployee.objects.create(
                shift=self.shift, employee=self.waiter
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            TableAssignment.objects.create(
                shift=self.shift, table=self.table, waiter=self.waiter
            )


class ShiftAdminTest(TestCase):
    def test_superuser_can_find_and_view_records_but_cannot_modify_them(self):
        admin = get_user_model().objects.create_superuser(
            username="site_admin"
        )
        self.client.force_login(admin)
        owner = EmployeeProfile.objects.create(
            user=admin, role=EmployeeProfile.Role.OWNER
        )
        user = get_user_model().objects.create_user(username="dining_waiter")
        waiter = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.WAITER
        )
        shift = Shift.objects.create(opened_by=owner)
        table = Table.objects.create(number=1)
        participant = ShiftEmployee.objects.create(
            shift=shift, employee=waiter
        )
        assignment = TableAssignment.objects.create(
            shift=shift, table=table, waiter=waiter
        )

        for obj, username in (
            (shift, admin.username),
            (participant, user.username),
            (assignment, user.username),
        ):
            with self.subTest(model=obj._meta.model_name):
                prefix = f"admin:shifts_{obj._meta.model_name}"
                response = self.client.get(
                    reverse(f"{prefix}_changelist"), {"q": username}
                )
                self.assertContains(response, username)
                rows = list(response.context["cl"].result_list)
                self.assertEqual(rows, [obj])
                change_url = reverse(f"{prefix}_change", args=[obj.pk])
                delete_url = reverse(f"{prefix}_delete", args=[obj.pk])
                self.assertEqual(self.client.get(change_url).status_code, 200)
                self.assertEqual(self.client.post(change_url).status_code, 403)
                self.assertEqual(self.client.post(delete_url).status_code, 403)
                add_url = reverse(f"{prefix}_add")
                self.assertEqual(self.client.post(add_url).status_code, 403)
