from django.urls import path

from apps.orders.views import (
    KitchenItemView,
    KitchenQueueView,
    KitchenReadyView,
    KitchenStartView,
    OrderDetailView,
    OrderItemDetailView,
    OrderItemsView,
    OrderListView,
    SendOrderToKitchenView,
)


app_name = "orders"

urlpatterns = [
    path("", OrderListView.as_view(), name="list"),
    path("<int:order_id>/", OrderDetailView.as_view(), name="detail"),
    path(
        "<int:order_id>/send-to-kitchen/",
        SendOrderToKitchenView.as_view(),
        name="send-to-kitchen",
    ),
    path("<int:order_id>/items/", OrderItemsView.as_view(), name="items"),
    path(
        "<int:order_id>/items/<int:item_id>/",
        OrderItemDetailView.as_view(),
        name="item-detail",
    ),
    path("kitchen/queue/", KitchenQueueView.as_view(), name="kitchen-queue"),
    path(
        "kitchen/queue/<int:item_id>/",
        KitchenItemView.as_view(),
        name="kitchen-item",
    ),
    path(
        "kitchen/queue/<int:item_id>/start/",
        KitchenStartView.as_view(),
        name="kitchen-start",
    ),
    path(
        "kitchen/queue/<int:item_id>/ready/",
        KitchenReadyView.as_view(),
        name="kitchen-ready",
    ),
]
