from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from config.views import api_health, health


urlpatterns = [
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path(
        "api/swagger/",
        SpectacularSwaggerView.as_view(url_name="api-schema"),
        name="api-swagger",
    ),
    path("api-auth/", include("rest_framework.urls")),
    path(
        "api/v1/",
        include([
            path("health/", api_health, name="api-health"),
            path("", include("apps.catalog.urls")),
            path("", include("apps.cart.urls")),
            path("", include("apps.staff.urls")),
            path("reservations/", include("apps.reservation_api.urls")),
            path("shifts/", include("apps.shifts.urls")),
            path("orders/", include("apps.orders.urls")),
            path("analytics/", include("apps.analytics.urls")),
        ]),
    ),
]
