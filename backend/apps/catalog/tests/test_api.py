from django.urls import reverse
from rest_framework.test import APITestCase

from apps.catalog.models import Category, Dish


class PublicCatalogTest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Супы")
        cls.dish = Dish.objects.create(
            name="Томатный суп", price="125.00", category=cls.category
        )
        cls.legacy_dish = Dish.objects.create(name="Десерт", price="80.00")
        Dish.objects.create(
            name="Грибной суп", price="150.00", category=cls.category,
            is_available=False,
        )

    def test_public_lists_ignore_invalid_authorization(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        categories = self.client.get(reverse("catalog:category-list"))
        self.assertEqual(categories.status_code, 200)
        self.assertEqual(
            categories.json(), [{"id": self.category.pk, "name": "Супы"}]
        )

        url = reverse("catalog:dish-list")
        dishes = self.client.get(url)
        self.assertEqual(dishes.status_code, 200)
        self.assertCountEqual(
            dishes.json(),
            [
                {
                    "id": self.legacy_dish.pk,
                    "name": "Десерт",
                    "price": "80.00",
                    "category_id": None,
                    "kitchen_station": "hot",
                },
                {
                    "id": self.dish.pk,
                    "name": "Томатный суп",
                    "price": "125.00",
                    "category_id": self.category.pk,
                    "kitchen_station": "hot",
                },
            ],
        )
        self.assertEqual(self.client.post(url).status_code, 405)

    def test_search_and_category_filters_work_together(self):
        url = reverse("catalog:dish-list")
        response = self.client.get(
            url, {"category_id": self.category.pk, "search": "ТОМат"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [dish["id"] for dish in response.json()], [self.dish.pk]
        )

        response = self.client.get(
            url, {"category_id": self.category.pk, "search": "Десерт"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_invalid_filter_values_return_field_errors(self):
        url = reverse("catalog:dish-list")
        for category_id in (0, ""):
            with self.subTest(category_id=category_id):
                response = self.client.get(
                    url, {"category_id": category_id, "search": "a" * 256}
                )
                self.assertEqual(response.status_code, 400)
                errors = response.json()
                self.assertEqual(set(errors), {"category_id", "search"})
                for messages in errors.values():
                    self.assertIsInstance(messages, list)
