from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view,
)
from rest_framework.exceptions import NotFound
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analytics import services
from apps.analytics.csv_export import REPORT_COLUMNS, export_report
from apps.analytics.serializers import (
    AnalyticsErrorSerializer,
    CompareFiltersSerializer,
    DishFiltersSerializer,
    PaymentMethodStatisticsSerializer,
    PeriodComparisonSerializer,
    PeriodFiltersSerializer,
    PopularDishSerializer,
    ShiftStatisticsSerializer,
    SummarySerializer,
    WaiterStatisticsSerializer,
)
from apps.shifts.models import Shift
from apps.shifts.services import MANAGER_ROLES
from apps.staff.permissions import IsEmployee
from config.schema import JWTErrorSerializer, VALIDATION_ERROR_SCHEMA


REPORTS = {
    "summary": (services.summary, SummarySerializer, False),
    "dishes": (services.popular_dishes, PopularDishSerializer, True),
    "payment-methods": (
        services.payment_methods, PaymentMethodStatisticsSerializer, True
    ),
    "shifts": (services.shift_statistics, ShiftStatisticsSerializer, True),
    "waiters": (services.waiter_statistics, WaiterStatisticsSerializer, True),
}

REPORT_ERRORS = {
    400: OpenApiResponse(
        VALIDATION_ERROR_SCHEMA, "Неверные параметры фильтрации."
    ),
    401: OpenApiResponse(JWTErrorSerializer, "Требуется Bearer JWT."),
    403: OpenApiResponse(AnalyticsErrorSerializer, "Нет доступа к аналитике."),
    404: OpenApiResponse(AnalyticsErrorSerializer, "Смена не найдена."),
}


def _validated_filters(query_params, serializer_class):
    serializer = serializer_class(data=query_params)
    serializer.is_valid(raise_exception=True)
    filters = serializer.validated_data
    shift_id = filters.get("shift_id")
    if shift_id is not None and not Shift.objects.filter(pk=shift_id).exists():
        raise NotFound("Указанная смена не найдена.")
    return filters


def _report_payload(report, query_params):
    calculate, output_serializer, many = REPORTS[report]
    filter_serializer = PeriodFiltersSerializer
    if report == "dishes":
        filter_serializer = DishFiltersSerializer
    filters = _validated_filters(query_params, filter_serializer)
    return output_serializer(calculate(**filters), many=many).data


@extend_schema(tags=["Аналитика"])
class AnalyticsAPIView(APIView):
    permission_classes = [IsEmployee]
    allowed_employee_roles = MANAGER_ROLES


class ReportView(AnalyticsAPIView):
    def get(self, request):
        return Response(_report_payload(self.report, request.query_params))


@extend_schema_view(get=extend_schema(
    summary="Получить общую статистику ресторана",
    description="Заказы считаются по дате создания, выручка — по дате оплаты.",
    parameters=[PeriodFiltersSerializer],
    responses={200: SummarySerializer, **REPORT_ERRORS},
))
class SummaryView(ReportView):
    report = "summary"


@extend_schema_view(get=extend_schema(
    summary="Получить статистику популярных блюд",
    description=(
        "Суммы рассчитаны по сохранённым ценам оплаченных позиций. "
        "Категория берётся из текущей карточки блюда."
    ),
    parameters=[DishFiltersSerializer],
    responses={200: PopularDishSerializer(many=True), **REPORT_ERRORS},
))
class PopularDishesView(ReportView):
    report = "dishes"


@extend_schema_view(get=extend_schema(
    summary="Получить статистику способов оплаты",
    description="Количество, сумма и доля выручки для каждого способа оплаты.",
    parameters=[PeriodFiltersSerializer],
    responses={
        200: PaymentMethodStatisticsSerializer(many=True), **REPORT_ERRORS,
    },
))
class PaymentMethodsView(ReportView):
    report = "payment-methods"


@extend_schema_view(get=extend_schema(
    summary="Получить статистику рабочих смен",
    description="Смены, пересекающие период, и показатели по каждой смене.",
    parameters=[PeriodFiltersSerializer],
    responses={200: ShiftStatisticsSerializer(many=True), **REPORT_ERRORS},
))
class ShiftStatisticsView(ReportView):
    report = "shifts"


@extend_schema_view(get=extend_schema(
    summary="Получить статистику официантов",
    description="Заказ учитывается у ответственного сотрудника из заказа.",
    parameters=[PeriodFiltersSerializer],
    responses={200: WaiterStatisticsSerializer(many=True), **REPORT_ERRORS},
))
class WaiterStatisticsView(ReportView):
    report = "waiters"


class ComparePeriodsView(AnalyticsAPIView):
    @extend_schema(
        summary="Сравнить два последовательных периода равной длины",
        description="При нулевом прошлом значении процент изменения равен null.",
        parameters=[CompareFiltersSerializer],
        responses={200: PeriodComparisonSerializer, **REPORT_ERRORS},
    )
    def get(self, request):
        filters = _validated_filters(
            request.query_params, CompareFiltersSerializer
        )
        comparison = services.compare_periods(**filters)
        return Response(PeriodComparisonSerializer(comparison).data)


class CSVReportRenderer(JSONRenderer):
    media_type = "text/csv"
    format = "csv"


class ExportReportView(AnalyticsAPIView):
    renderer_classes = [JSONRenderer, CSVReportRenderer]

    def finalize_response(self, request, response, *args, **kwargs):
        # The download is an HttpResponse. DRF responses contain API errors.
        if isinstance(response, Response):
            response.content_type = "application/json"
        return super().finalize_response(request, response, *args, **kwargs)

    @extend_schema(
        summary="Скачать CSV-отчёт",
        description=(
            "Отчёт с UTF-8 BOM использует те же фильтры и показатели, "
            "что и JSON. sort и limit применяются в отчёте dishes."
        ),
        parameters=[
            DishFiltersSerializer,
            OpenApiParameter(
                "report", str, OpenApiParameter.PATH,
                required=True, enum=list(REPORT_COLUMNS),
            ),
            OpenApiParameter(
                "Content-Disposition", str, OpenApiParameter.HEADER,
                response=[200], description="Имя файла для скачивания.",
            ),
        ],
        responses={
            (200, "text/csv"): OpenApiTypes.BINARY,
            **{
                (code, "application/json"): error
                for code, error in REPORT_ERRORS.items()
            },
            (404, "application/json"): OpenApiResponse(
                AnalyticsErrorSerializer, "Отчёт или смена не найдены."
            ),
        },
    )
    def get(self, request, report):
        if report not in REPORTS:
            raise NotFound("Отчёт не найден.")
        payload = _report_payload(report, request.query_params)
        return export_report(report, payload)
