from base64 import b64encode
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase
from rest_framework.views import APIView
from apps.catalog.models import Dish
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
