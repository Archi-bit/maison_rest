from django.contrib import admin

from apps.catalog.models import Dish


@admin.register(Dish)
class DishAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "price", "is_available", "kitchen_station")
    list_filter = ("is_available", "kitchen_station")
    search_fields = ("name",)

    def has_delete_permission(self, request, obj=None):
        return False
