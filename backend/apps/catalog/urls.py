from django.urls import path

from apps.catalog.views import category_list, dish_detail, dish_list

app_name = "catalog"

urlpatterns = [
    path("catalog/categories/", category_list, name="category-list"),
    path("catalog/dishes/", dish_list, name="dish-list"),
    path("catalog/dishes/<int:dish_id>/", dish_detail, name="dish-detail"),
]
