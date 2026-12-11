from django.urls import path

from apps.reservation_api.views import (
    CancelReservationView,
    ConfirmReservationView,
    ReservationListCreateView,
    SeatReservationView,
    reservation_tables,
)


app_name = "reservations"
urlpatterns = [
    path("", ReservationListCreateView.as_view(), name="list-create"),
    path("tables/", reservation_tables, name="tables"),
    path(
        "<int:reservation_id>/confirm/", ConfirmReservationView.as_view(),
        name="confirm",
    ),
    path(
        "<int:reservation_id>/cancel/", CancelReservationView.as_view(),
        name="cancel",
    ),
    path("<int:reservation_id>/seat/", SeatReservationView.as_view(), name="seat"),
]
