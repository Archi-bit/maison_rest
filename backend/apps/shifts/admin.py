from django.contrib import admin

from apps.shifts.models import Shift, ShiftEmployee, TableAssignment


class ShiftReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Shift)
class ShiftAdmin(ShiftReadOnlyAdmin):
    list_display = ("id", "status", "opened_at", "closed_at", "opened_by", "closed_by")
    list_filter = ("status", "opened_at")
    list_select_related = ("opened_by__user", "closed_by__user")
    search_fields = (
        "=id",
        "opened_by__user__username",
        "opened_by__user__first_name",
        "opened_by__user__last_name",
    )
    ordering = ("-opened_at",)


@admin.register(ShiftEmployee)
class ShiftEmployeeAdmin(ShiftReadOnlyAdmin):
    list_display = ("shift", "employee", "added_at")
    list_filter = ("shift__status", "employee__role", "added_at")
    list_select_related = ("shift", "employee__user")
    search_fields = (
        "=shift__id",
        "employee__user__username",
        "employee__user__first_name",
        "employee__user__last_name",
    )


@admin.register(TableAssignment)
class TableAssignmentAdmin(ShiftReadOnlyAdmin):
    list_display = ("shift", "table", "waiter", "assigned_at", "ended_at")
    list_filter = ("shift__status", "assigned_at", "ended_at")
    list_select_related = ("shift", "table", "waiter__user")
    search_fields = (
        "=shift__id",
        "=table__number",
        "waiter__user__username",
        "waiter__user__first_name",
        "waiter__user__last_name",
    )
