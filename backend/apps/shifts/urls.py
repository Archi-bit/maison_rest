from django.urls import path

from apps.shifts.views import (
    CurrentShiftView,
    OpenShiftView,
    ShiftEmployeesView,
    TableAssignmentsView,
)


app_name = "shifts"

urlpatterns = [
    path("", OpenShiftView.as_view(), name="open"),
    path("current/", CurrentShiftView.as_view(), name="current"),
    path("current/employees/", ShiftEmployeesView.as_view(), name="employees"),
    path(
        "current/table-assignments/",
        TableAssignmentsView.as_view(),
        name="table-assignments",
    ),
]
