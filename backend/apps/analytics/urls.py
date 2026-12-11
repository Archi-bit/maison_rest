from django.urls import path

from apps.analytics.views import (
    ComparePeriodsView,
    ExportReportView,
    PaymentMethodsView,
    PopularDishesView,
    ShiftStatisticsView,
    SummaryView,
    WaiterStatisticsView,
)


app_name = "analytics"

urlpatterns = [
    path("summary/", SummaryView.as_view(), name="summary"),
    path("dishes/", PopularDishesView.as_view(), name="dishes"),
    path(
        "payment-methods/", PaymentMethodsView.as_view(), name="payment-methods"
    ),
    path("shifts/", ShiftStatisticsView.as_view(), name="shifts"),
    path("waiters/", WaiterStatisticsView.as_view(), name="waiters"),
    path("compare/", ComparePeriodsView.as_view(), name="compare"),
    path("export/<slug:report>/", ExportReportView.as_view(), name="export"),
]
