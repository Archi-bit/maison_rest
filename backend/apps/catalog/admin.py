from django.contrib import admin

from apps.catalog.models import Category, Dish


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Dish)
class DishAdmin(admin.ModelAdmin):
    list_display = (
        "id", "name", "category", "price", "is_available", "kitchen_station"
    )
    list_filter = ("category", "is_available", "kitchen_station")
    search_fields = ("name",)

    def has_delete_permission(self, request, obj=None):
        return False
