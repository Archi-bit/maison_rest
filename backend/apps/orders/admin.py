from django.contrib import admin

from apps.orders.models import Order, OrderItem


class ReadOnlyOrderAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    fields = (
        "dish", "quantity", "unit_price", "line_total", "comment",
        "preparation_status", "queued_at", "served_at",
    )
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(ReadOnlyOrderAdmin):
    list_display = (
        "number", "table", "employee", "status", "total", "created_at",
    )
    list_filter = ("status", "created_at")
    list_select_related = ("table", "employee__user")
    search_fields = ("=id",)
    readonly_fields = (
        "number", "created_at", "updated_at", "sent_to_kitchen_at",
    )
    ordering = ("-pk",)
    inlines = (OrderItemInline,)


@admin.register(OrderItem)
class OrderItemAdmin(ReadOnlyOrderAdmin):
    list_display = (
        "order", "dish", "quantity", "unit_price", "line_total", "station",
        "preparation_status", "queued_at",
    )
    list_filter = ("preparation_status", "dish__kitchen_station")
    list_select_related = ("order", "dish")
    search_fields = ("=order__id", "dish__name")
    readonly_fields = ("line_total",)

    @admin.display(
        description="Кухонная станция", ordering="dish__kitchen_station"
    )
    def station(self, item):
        return item.dish.get_kitchen_station_display()
