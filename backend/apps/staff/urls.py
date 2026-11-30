from django.urls import path

from apps.staff.views import (
    StaffLoginView,
    StaffMeView,
    StaffPasswordResetConfirmView,
    StaffPasswordResetView,
    StaffTokenRefreshView,
)


app_name = "staff"

urlpatterns = [
    path("staff/login/", StaffLoginView.as_view(), name="login"),
    path(
        "staff/token/refresh/",
        StaffTokenRefreshView.as_view(),
        name="token-refresh",
    ),
    path("staff/me/", StaffMeView.as_view(), name="me"),
    path(
        "staff/password-reset/", StaffPasswordResetView.as_view(), name="password-reset"
    ),
    path(
        "staff/password-reset/confirm/",
        StaffPasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
]
