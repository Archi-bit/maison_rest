from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.catalog.models import Dish
from apps.orders.models import Order
from apps.reservations.models import Table
from apps.shifts.models import Shift
from apps.staff.models import EmployeeProfile


class OrderConcurrencyTest(TransactionTestCase):
    def test_concurrent_additions_include_both_items_in_total(self):
        user = get_user_model().objects.create_user(username="manager")
        employee = EmployeeProfile.objects.create(
            user=user, role=EmployeeProfile.Role.ADMIN
        )
        shift = Shift.objects.create(opened_by=employee)
        table = Table.objects.create(number=1)
        order = Order.objects.create(
            table=table, shift=shift, employee=employee
        )
        soup = Dish.objects.create(name="Суп", price=Decimal("125.10"))
        salad = Dish.objects.create(name="Салат", price=Decimal("23.45"))
        barrier = Barrier(2)
        url = reverse("orders:items", kwargs={"order_id": order.pk})
        access = RefreshToken.for_user(user).access_token

        def add_item(dish_id, quantity):
            close_old_connections()
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                response = client.post(
                    url, {"dish_id": dish_id, "quantity": quantity},
                    format="json", HTTP_AUTHORIZATION=f"Bearer {access}",
                )
                return response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = (
                executor.submit(add_item, soup.pk, 2),
                executor.submit(add_item, salad.pk, 3),
            )
            codes = [request.result(timeout=15) for request in requests]

        self.assertEqual(codes, [201, 201])
        self.assertCountEqual(
            list(order.items.values_list("dish_id", "quantity")),
            [(soup.pk, 2), (salad.pk, 3)],
        )
        order.refresh_from_db()
        self.assertEqual(order.total, Decimal("320.55"))
