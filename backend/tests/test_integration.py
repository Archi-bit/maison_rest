import csv
from base64 import b64encode
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory, APITestCase
from rest_framework.views import APIView

from apps.catalog.models import Category, Dish
from apps.reservations.models import Table
from apps.staff.models import EmployeeProfile

class APIIntegrationTest(APITestCase):
    password = "Integration-Test-Compass-42!"

    @classmethod
    def setUpTestData(cls):
        cls.employee = get_user_model().objects.create_user(
            username="integration_waiter", password=cls.password
        )
        EmployeeProfile.objects.create(
            user=cls.employee, role=EmployeeProfile.Role.WAITER
        )
        cls.dish = Dish.objects.create(name="Суп", price="125.00")

    def login(self):
        response = self.client.post(
            reverse("staff:login"),
            {"username": self.employee.username, "password": self.password},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_default_drf_policy_requires_jwt_even_with_a_session_or_basic_auth(self):
        class ProtectedView(APIView):
            def get(self, request):
                return Response({"username": request.user.username})

        factory = APIRequestFactory()
        credentials = b64encode(
            f"{self.employee.username}:{self.password}".encode()
        ).decode()
        access = self.login()["access"]
        for session_user in (AnonymousUser(), self.employee):
            for authorization, expected_status in (
                ("", 401),
                (f"Basic {credentials}", 401),
                ("Bearer invalid", 401),
                (f"Bearer {access}", 200),
            ):
                with self.subTest(
                    session=session_user.is_authenticated,
                    authorization=authorization.split(" ")[0],
                ):
                    request = factory.get("/", HTTP_AUTHORIZATION=authorization)
                    request.user = session_user
                    response = ProtectedView.as_view()(request)
                    self.assertEqual(response.status_code, expected_status)
                    if expected_status == 200:
                        self.assertEqual(
                            response.data, {"username": self.employee.username}
                        )

    def test_staff_jwt_and_guest_cart_work_in_the_same_client(self):
        cart = self.client.post(reverse("guest-cart"))
        self.assertEqual(cart.status_code, 201)
        cart_headers = {"HTTP_X_CART_TOKEN": cart["X-Cart-Token"]}
        item = self.client.post(
            reverse("cart-items"),
            {"dish_id": self.dish.pk, "quantity": 2},
            format="json",
            **cart_headers,
        )
        self.assertEqual(item.status_code, 201)

        tokens = self.login()
        refresh = self.client.post(
            reverse("staff:token-refresh"),
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh.status_code, 200)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {refresh.json()['access']}"
        )
        profile = self.client.get(reverse("staff:me"))
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["role"], EmployeeProfile.Role.WAITER)

        item_url = reverse("cart-item-detail", kwargs={"item_id": item.json()["id"]})
        updated = self.client.patch(
            item_url, {"quantity": 3}, format="json", **cart_headers
        )
        self.assertEqual(updated.status_code, 200)
        summary = self.client.get(reverse("guest-cart"), **cart_headers)
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(
            summary.json(), {"total_quantity": 3, "total_price": "375.00"}
        )

        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired-or-invalid")
        self.assertEqual(self.client.get(reverse("staff:me")).status_code, 401)
        self.assertEqual(self.client.delete(item_url, **cart_headers).status_code, 204)
        summary = self.client.get(reverse("guest-cart"), **cart_headers)
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["total_quantity"], 0)

    def test_public_health_and_docs_ignore_invalid_jwt(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired-or-invalid")
        for name in ("api-health", "api-schema", "api-swagger"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_unavailable_dish_cannot_be_added_or_changed_in_guest_cart(self):
        cart = self.client.post(reverse("guest-cart"))
        token = {"HTTP_X_CART_TOKEN": cart["X-Cart-Token"]}
        items_url = reverse("cart-items")
        payload = {"dish_id": self.dish.pk, "quantity": 1}
        item = self.client.post(items_url, payload, **token)
        self.assertEqual(item.status_code, 201)
        item_url = reverse("cart-item-detail", args=[item.json()["id"]])

        Dish.objects.filter(pk=self.dish.pk).update(is_available=False)
        dishes = self.client.get(reverse("catalog:dish-list"))
        self.assertEqual(dishes.json(), [])
        add = self.client.post(items_url, payload, **token)
        self.assertEqual(add.status_code, 400)
        edit = self.client.patch(item_url, {"quantity": 2}, **token)
        self.assertEqual(edit.status_code, 400)
        self.assertIn("dish_id", edit.json())
        summary = self.client.get(reverse("guest-cart"), **token)
        self.assertEqual(summary.json()["total_quantity"], 1)
        deleted = self.client.delete(item_url, **token)
        self.assertEqual(deleted.status_code, 204)


class RestaurantServiceIntegrationTest(APITestCase):
    password = "Integration-Test-Compass-42!"

    @classmethod
    def setUpTestData(cls):
        for username, role in (
            ("manager", EmployeeProfile.Role.ADMIN),
            ("waiter", EmployeeProfile.Role.WAITER),
            ("other_waiter", EmployeeProfile.Role.WAITER),
            ("cook", EmployeeProfile.Role.COOK),
        ):
            user = get_user_model().objects.create_user(
                username=username, password=cls.password
            )
            profile = EmployeeProfile.objects.create(user=user, role=role)
            setattr(cls, username, profile)
        cls.table = Table.objects.create(number=12, capacity=4)
        cls.category = Category.objects.create(name="Супы")
        cls.dish = Dish.objects.create(
            name="Томатный суп", price="125.50", category=cls.category
        )

    def staff_client(self, employee):
        client = APIClient()
        login = client.post(reverse("staff:login"), {
            "username": employee.user.username, "password": self.password,
        }, format="json")
        self.assertEqual(login.status_code, 200, login.content)
        access = login.json()["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        return client

    def post(self, client, name, data=None, *, args=(), expected=200):
        response = client.post(reverse(name, args=args), data, format="json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_reserved_table_service_is_reflected_in_json_and_csv(self):
        manager = self.staff_client(self.manager)
        waiter = self.staff_client(self.waiter)
        other_waiter = self.staff_client(self.other_waiter)
        cook = self.staff_client(self.cook)
        shift = self.post(manager, "shifts:open", expected=201)
        shift_filter = {"shift_id": shift["id"]}
        for employee in (self.waiter, self.other_waiter, self.cook):
            self.post(
                manager, "shifts:employees", {"employee_id": employee.pk},
                expected=201,
            )

        table = self.client.get(reverse("reservations:tables")).json()[0]
        starts = timezone.now() - timedelta(minutes=5)
        with patch(
            "apps.reservations.services.timezone.now",
            return_value=starts - timedelta(minutes=1),
        ):
            booking = self.post(self.client, "reservations:list-create", {
                "table_id": table["id"],
                "guest_name": "Тестовый гость",
                "party_size": 2,
                "starts_at": starts.isoformat(),
                "ends_at": (starts + timedelta(hours=1)).isoformat(),
            }, expected=201)
        booking_args = [booking["id"]]
        table_payload = {"table_id": table["id"]}
        self.assertEqual(booking["status"], "pending")
        self.post(
            waiter, "reservations:confirm", args=booking_args, expected=403,
        )
        confirmed = self.post(manager, "reservations:confirm", args=booking_args)
        self.assertEqual(confirmed["status"], "confirmed")
        self.post(manager, "orders:list", table_payload, expected=409)
        seated = self.post(manager, "reservations:seat", args=booking_args)
        self.assertEqual(seated["status"], "seated")
        self.assertEqual(seated["shift_id"], shift["id"])

        tables_url = reverse("shifts:my-tables")
        assigned_tables = waiter.get(tables_url).json()
        self.assertEqual(len(assigned_tables), 1)
        self.assertEqual(assigned_tables[0]["table_id"], table["id"])
        self.assertEqual(assigned_tables[0]["status"], "occupied")
        self.assertEqual(assigned_tables[0]["active_orders"], [])
        self.assertEqual(other_waiter.get(tables_url).json(), [])
        self.post(manager, "shifts:close", shift_filter, expected=409)
        self.post(other_waiter, "orders:list", table_payload, expected=403)

        order = self.post(waiter, "orders:list", table_payload, expected=201)
        order_args = [order["id"]]
        order_url = reverse("orders:detail", args=order_args)
        self.assertEqual(other_waiter.get(order_url).status_code, 404)
        self.post(
            manager, "reservations:cancel", args=booking_args, expected=409,
        )
        dishes = self.client.get(
            reverse("catalog:dish-list"), {"category_id": self.category.pk},
        )
        self.assertEqual(dishes.status_code, 200)
        item = self.post(waiter, "orders:items", {
            "dish_id": dishes.json()[0]["id"], "quantity": 2,
        }, args=order_args, expected=201)
        self.assertEqual(item["unit_price"], "125.50")
        queued = self.post(waiter, "orders:send-to-kitchen", args=order_args)
        self.assertEqual(queued["status"], "accepted")

        kitchen_args = [item["id"]]
        queue_url = reverse("orders:kitchen-queue")
        self.assertEqual(waiter.get(queue_url).status_code, 403)
        queue = cook.get(queue_url, {"station": "hot", "status": "pending"})
        self.assertEqual([row["id"] for row in queue.json()], kitchen_args)
        cooking = self.post(cook, "orders:kitchen-start", args=kitchen_args)
        self.assertEqual(cooking["preparation_status"], "cooking")
        ready = self.post(cook, "orders:kitchen-ready", args=kitchen_args)
        self.assertEqual(ready["preparation_status"], "ready")
        self.assertEqual(waiter.get(order_url).json()["status"], "ready")
        serve_args = [order["id"], item["id"]]
        self.post(
            other_waiter, "orders:serve-item", args=serve_args, expected=404,
        )
        served = self.post(waiter, "orders:serve-item", args=serve_args)
        self.assertEqual(served["preparation_status"], "served")
        self.assertIsNotNone(served["served_at"])
        self.assertEqual(waiter.get(order_url).json()["status"], "served")
        self.post(waiter, "orders:complete", args=order_args, expected=409)
        payment_payload = {"method": "card"}
        self.post(
            waiter, "orders:payment", payment_payload, args=order_args,
            expected=403,
        )

        paid = self.post(
            manager, "orders:payment", payment_payload, args=order_args,
            expected=201,
        )
        self.assertEqual((paid["status"], paid["amount"]), ("paid", "251.00"))
        self.post(
            manager, "orders:payment", {"method": "cash"}, args=order_args,
            expected=409,
        )
        self.post(manager, "shifts:close", shift_filter, expected=409)
        completed = self.post(waiter, "orders:complete", args=order_args)
        self.assertEqual(completed["status"], "completed")
        edited = waiter.patch(order_url, {"comment": "Изменение"})
        self.assertEqual(edited.status_code, 409)
        self.assertEqual(waiter.get(tables_url).json(), [])
        bookings = manager.get(reverse("reservations:list-create")).json()
        self.assertEqual(bookings[0]["status"], "completed")
        workload = manager.get(reverse("shifts:waiter-workload")).json()
        self.assertEqual([row["active_table_count"] for row in workload], [0, 0])
        closed = self.post(manager, "shifts:close", shift_filter)
        self.assertEqual(closed["status"], "closed")

        summary_url = reverse("analytics:summary")
        self.assertEqual(waiter.get(summary_url, shift_filter).status_code, 403)
        summary = manager.get(summary_url, shift_filter)
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json(), {
            "revenue": "251.00", "created_orders": 1, "paid_orders": 1,
            "completed_orders": 1, "cancelled_orders": 0,
            "average_check": "251.00", "dishes_sold": 2,
        })
        waiters = manager.get(reverse("analytics:waiters"), shift_filter).json()
        self.assertEqual(waiters[0]["waiter_id"], self.waiter.pk)
        self.assertEqual(waiters[0]["revenue"], "251.00")
        dishes = manager.get(reverse("analytics:dishes"), shift_filter)
        dish_report = dishes.json()[0]
        self.assertEqual(dish_report["category"], self.category.name)
        download = manager.get(
            reverse("analytics:export", args=["dishes"]), shift_filter,
            HTTP_ACCEPT="text/csv", HTTP_ORIGIN="http://localhost:5173",
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(
            download["Content-Disposition"], 'attachment; filename="maison-dishes.csv"',
        )
        self.assertIn(
            "Content-Disposition", download["Access-Control-Expose-Headers"],
        )
        csv_text = download.content.decode("utf-8-sig")
        rows = list(csv.DictReader(StringIO(csv_text)))
        self.assertEqual(rows, [{
            "ID блюда": str(dish_report["dish_id"]),
            "Блюдо": dish_report["name"],
            "Категория": dish_report["category"],
            "Продано единиц": str(dish_report["quantity_sold"]),
            "Выручка": dish_report["revenue"],
        }])
