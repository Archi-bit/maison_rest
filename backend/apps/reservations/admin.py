from django.contrib import admin

from apps.reservations.models import Table


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ("number", "capacity", "id")
    ordering = ("number",)
    search_fields = ("=number", "=id")

    def has_delete_permission(self, request, obj=None):
        return False
