from django.urls import path

from apps.catalog.views import category_list, dish_list

app_name = "catalog"

urlpatterns = [
    path("catalog/categories/", category_list, name="category-list"),
    path("catalog/dishes/", dish_list, name="dish-list"),
]
