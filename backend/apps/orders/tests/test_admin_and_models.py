from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Dish
from apps.orders.models import Order, OrderItem, PreparationStatus
from apps.reservations.models import Table
from apps.shifts.models import Shift
from apps.staff.models import EmployeeProfile


class OrderAdminAndModelsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(username="owner")
        owner = EmployeeProfile.objects.create(
            user=cls.user, role=EmployeeProfile.Role.OWNER
        )
        shift = Shift.objects.create(opened_by=owner)
        table = Table.objects.create(number=1)
        cls.order = Order.objects.create(
            shift=shift, table=table, employee=owner
        )
        cls.dish = Dish.objects.create(name="Томатный суп", price="35.20")

    def test_admin_shows_order_and_positions_and_rejects_mutations(self):
        item = self.order.items.create(
            dish=self.dish, quantity=1, unit_price=self.dish.price
        )
        self.client.force_login(self.user)

        orders_url = reverse("admin:orders_order_changelist")
        response = self.client.get(orders_url, {"q": self.order.number})
        self.assertEqual(response.status_code, 200)
        rows = list(response.context["cl"].result_list)
        self.assertEqual(rows, [self.order])

        order_url = reverse("admin:orders_order_change", args=[self.order.pk])
        self.assertContains(self.client.get(order_url), self.dish.name)

        for obj in (self.order, item):
            admin_model = f"admin:orders_{obj._meta.model_name}"
            changes = reverse(f"{admin_model}_change", args=[obj.pk])
            self.assertEqual(self.client.get(changes).status_code, 200)
            for action, args in (
                ("add", []), ("change", [obj.pk]), ("delete", [obj.pk]),
            ):
                with self.subTest(model=admin_model, action=action):
                    url = reverse(f"{admin_model}_{action}", args=args)
                    self.assertEqual(self.client.post(url).status_code, 403)

    def test_database_rejects_an_invalid_item_quantity_and_price(self):
        for quantity, unit_price in ((0, "35.20"), (1, "-0.01")):
            with self.subTest(quantity=quantity, unit_price=unit_price):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    OrderItem.objects.create(
                        order=self.order,
                        dish=self.dish,
                        quantity=quantity,
                        unit_price=unit_price,
                    )

    def test_admin_filters_positions_by_preparation_status(self):
        item = self.order.items.create(
            dish=self.dish, quantity=1, unit_price=self.dish.price
        )
        self.client.force_login(self.user)
        items_url = reverse("admin:orders_orderitem_changelist")

        response = self.client.get(
            items_url, {"preparation_status__exact": PreparationStatus.PENDING}
        )

        self.assertContains(response, "Горячий цех")
        self.assertEqual(list(response.context["cl"].result_list), [item])
