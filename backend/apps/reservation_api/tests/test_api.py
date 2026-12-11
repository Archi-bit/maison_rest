from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.orders.models import Order
from apps.reservations.models import Reservation, Table
from apps.shifts.models import Shift, ShiftEmployee, TableAssignment
from apps.staff.models import EmployeeProfile


class ReservationAPITest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.table = Table.objects.create(number=42, capacity=4)
        for role in EmployeeProfile.Role:
            user = get_user_model().objects.create_user(username=role.value)
            profile = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, role.value, profile)

    def setUp(self):
        self.reservations_url = reverse("reservations:list-create")
        self.starts_at = timezone.now() + timedelta(hours=1)
        self.ends_at = self.starts_at + timedelta(hours=2)

    def authenticate(self, employee):
        access = RefreshToken.for_user(employee.user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def submit(self, **fields):
        payload = {
            "table_id": self.table.pk,
            "guest_name": "Камила",
            "party_size": 3,
            "starts_at": self.starts_at.isoformat(),
            "ends_at": self.ends_at.isoformat(),
            **fields,
        }
        return self.client.post(self.reservations_url, payload, format="json")

    def transition(self, action, reservation_id):
        url = reverse(f"reservations:{action}", args=[reservation_id])
        return self.client.post(url)

    def test_table_directory_exposes_only_public_fields(self):
        other_table = Table.objects.create(number=2)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        url = reverse("reservations:tables")

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [
            {"id": other_table.pk, "number": 2, "capacity": None},
            {"id": self.table.pk, "number": 42, "capacity": 4},
        ])
        self.assertEqual(self.client.post(url).status_code, 405)

    def test_public_creation_and_active_manager_permissions(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        response = self.submit(status="confirmed", shift_id=123)
        self.assertEqual(response.status_code, 201, response.data)
        reservation = response.json()
        self.assertEqual(reservation["status"], "pending")
        self.assertIsNone(reservation["shift_id"])
        self.client.credentials()

        self.assertEqual(self.client.get(self.reservations_url).status_code, 401)
        actions = ("confirm", "cancel", "seat")
        for action in actions:
            response = self.transition(action, reservation["id"])
            self.assertEqual(response.status_code, 401)

        for employee in (self.cook, self.waiter):
            self.authenticate(employee)
            self.assertEqual(self.client.get(self.reservations_url).status_code, 403)
            for action in actions:
                response = self.transition(action, reservation["id"])
                self.assertEqual(response.status_code, 403)

        self.authenticate(self.owner)
        response = self.client.get(self.reservations_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [reservation])
        self.owner.user.is_active = False
        self.owner.user.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.reservations_url).status_code, 401)
        response = self.transition("confirm", reservation["id"])
        self.assertEqual(response.status_code, 401)

    def test_creation_validates_table_capacity_and_time(self):
        past = timezone.now() - timedelta(minutes=1)
        for fields, field_name in (
            ({"table_id": self.table.pk + 100}, "table_id"),
            ({"party_size": 5}, "party_size"),
            ({"starts_at": past.isoformat()}, "starts_at"),
            ({"ends_at": self.starts_at.isoformat()}, "ends_at"),
        ):
            with self.subTest(fields=fields):
                response = self.submit(**fields)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field_name, response.json())
        self.assertFalse(Reservation.objects.exists())

    def test_confirmed_booking_blocks_overlap_until_cancelled(self):
        first = self.submit().json()["id"]
        another = self.submit().json()["id"]
        self.authenticate(self.admin)

        confirmed = self.transition("confirm", first)
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertEqual(confirmed.json()["status"], "confirmed")
        self.assertEqual(self.transition("confirm", another).status_code, 409)
        self.assertEqual(self.submit().status_code, 409)
        self.assertEqual(
            self.submit(
                starts_at=self.ends_at.isoformat(),
                ends_at=(self.ends_at + timedelta(hours=1)).isoformat(),
            ).status_code,
            201,
        )
        cancelled = self.transition("cancel", first)
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        self.assertEqual(self.transition("confirm", another).status_code, 200)

    def test_cancel_seated_party_only_without_active_orders(self):
        shift = Shift.objects.create(opened_by=self.owner)
        ShiftEmployee.objects.create(shift=shift, employee=self.waiter)
        reservation = Reservation.objects.create(
            table=self.table, status=Reservation.Status.CONFIRMED,
            guest_name="Камила", party_size=2, ends_at=self.ends_at,
            starts_at=timezone.now() - timedelta(minutes=1),
        )
        self.authenticate(self.admin)
        seated = self.transition("seat", reservation.pk)
        self.assertEqual(seated.status_code, 200, seated.data)
        self.assertEqual(seated.json()["status"], "seated")
        assignment = TableAssignment.objects.get(shift=shift, table=self.table)
        self.assertEqual(assignment.waiter_id, self.waiter.pk)

        order = Order.objects.create(
            shift=shift, table=self.table, employee=self.waiter
        )
        self.assertEqual(self.transition("cancel", reservation.pk).status_code, 409)
        order.status = Order.Status.CANCELLED
        order.save(update_fields=["status"])
        cancelled = self.transition("cancel", reservation.pk)
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        assignment.refresh_from_db()
        self.assertIsNotNone(assignment.ended_at)

    def test_cannot_confirm_started_booking_at_a_table_with_active_orders(self):
        shift = Shift.objects.create(opened_by=self.owner)
        reservation = Reservation.objects.create(
            table=self.table, guest_name="Камила", party_size=2,
            starts_at=timezone.now() - timedelta(minutes=1), ends_at=self.ends_at,
        )
        Order.objects.create(shift=shift, table=self.table, employee=self.admin)
        self.authenticate(self.admin)

        response = self.transition("confirm", reservation.pk)

        self.assertEqual(response.status_code, 409)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Reservation.Status.PENDING)

    def test_seating_requires_an_active_assigned_waiter_in_shift(self):
        shift = Shift.objects.create(opened_by=self.owner)
        ShiftEmployee.objects.create(shift=shift, employee=self.cook)
        reservation = Reservation.objects.create(
            table=self.table, status=Reservation.Status.CONFIRMED,
            guest_name="Камила", party_size=2, ends_at=self.ends_at,
            starts_at=timezone.now() - timedelta(minutes=1),
        )
        assignment = TableAssignment.objects.create(
            shift=shift, table=self.table, waiter=self.cook
        )
        self.authenticate(self.admin)
        self.assertEqual(self.transition("seat", reservation.pk).status_code, 409)

        assignment.waiter = self.waiter
        assignment.save(update_fields=["waiter"])
        self.assertEqual(self.transition("seat", reservation.pk).status_code, 409)

        ShiftEmployee.objects.create(shift=shift, employee=self.waiter)
        self.waiter.user.is_active = False
        self.waiter.user.save(update_fields=["is_active"])
        self.assertEqual(self.transition("seat", reservation.pk).status_code, 409)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Reservation.Status.CONFIRMED)
        self.assertIsNone(reservation.shift_id)

        self.waiter.user.is_active = True
        self.waiter.user.save(update_fields=["is_active"])
        seated = self.transition("seat", reservation.pk)
        self.assertEqual(seated.status_code, 200, seated.data)
        self.assertEqual(TableAssignment.objects.get(shift=shift).pk, assignment.pk)


class ReservationSchemaTest(SimpleTestCase):
    def test_table_directory_schema_is_public_and_read_only(self):
        response = self.client.get(
            reverse("api-schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        operations = schema["paths"][reverse("reservations:tables")]
        self.assertEqual(set(operations), {"get"})
        operation = operations["get"]
        self.assertFalse(any(operation.get("security", [])))
        self.assertEqual(operation["tags"], ["Бронирования"])
        content = operation["responses"]["200"]["content"]
        body = content["application/json"]["schema"]
        self.assertEqual(body["type"], "array")
        name = body["items"]["$ref"].rsplit("/", 1)[-1]
        fields = schema["components"]["schemas"][name]["properties"]
        self.assertEqual(set(fields), {"id", "number", "capacity"})
        self.assertTrue(fields["capacity"]["nullable"])
