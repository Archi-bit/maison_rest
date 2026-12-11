from django.urls import path

from apps.shifts.views import (
    AutoAssignTableView,
    ClosedShiftView,
    CloseCurrentShiftView,
    CurrentShiftView,
    MyTablesView,
    OpenShiftView,
    ReassignTableView,
    ShiftEmployeesView,
    TableAssignmentsView,
    WaiterWorkloadView,
)


app_name = "shifts"

urlpatterns = [
    path("", OpenShiftView.as_view(), name="open"),
    path("current/", CurrentShiftView.as_view(), name="current"),
    path("current/close/", CloseCurrentShiftView.as_view(), name="close"),
    path("<int:shift_id>/", ClosedShiftView.as_view(), name="closed-detail"),
    path("current/employees/", ShiftEmployeesView.as_view(), name="employees"),
    path(
        "current/table-assignments/",
        TableAssignmentsView.as_view(),
        name="table-assignments",
    ),
    path("current/my-tables/", MyTablesView.as_view(), name="my-tables"),
    path(
        "current/waiter-workload/",
        WaiterWorkloadView.as_view(),
        name="waiter-workload",
    ),
    path(
        "current/table-assignments/auto/",
        AutoAssignTableView.as_view(),
        name="table-assignment-auto",
    ),
    path(
        "current/table-assignments/<int:table_id>/",
        ReassignTableView.as_view(),
        name="table-assignment-detail",
    ),
]
