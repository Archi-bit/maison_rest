from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.reservation_api.serializers import (
    ReservationErrorSerializer,
    ReservationRequestSerializer,
    ReservationSerializer,
    ReservationTableSerializer,
    ReservationValidationErrorSerializer,
)
from apps.reservations.models import Reservation, Table
from apps.reservations.services import (
    ReservationConflict,
    cancel_reservation,
    confirm_reservation,
    request_reservation,
    seat_reservation,
)
from apps.shifts.models import Shift
from apps.shifts.services import MANAGER_ROLES
from apps.staff.permissions import IsEmployee
from config.schema import JWTErrorSerializer


AUTH_ERRORS = {
    401: OpenApiResponse(
        response=JWTErrorSerializer,
        description="Требуется действующий Bearer JWT.",
    ),
    403: OpenApiResponse(
        response=ReservationErrorSerializer,
        description="У сотрудника нет доступа к операции.",
    ),
}
RESERVATION_NOT_FOUND = OpenApiResponse(
    response=ReservationErrorSerializer, description="Бронирование не найдено."
)


@extend_schema(
    tags=["Бронирования"],
    summary="Получить справочник столов",
    description="Публичный справочник номеров и вместимости столов.",
    responses={200: ReservationTableSerializer(many=True)},
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def reservation_tables(request):
    tables = Table.objects.order_by("number")
    return Response(ReservationTableSerializer(tables, many=True).data)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "reservation_conflict"


@extend_schema(tags=["Бронирования"])
class ReservationAPIView(APIView):
    permission_classes = [IsEmployee]
    allowed_employee_roles = MANAGER_ROLES

    def handle_exception(self, exc):
        if isinstance(exc, Reservation.DoesNotExist):
            exc = NotFound("Бронирование не найдено.")
        elif isinstance(exc, Shift.DoesNotExist):
            exc = NotFound("Открытой рабочей смены нет.")
        elif isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict)
        elif isinstance(exc, ReservationConflict):
            exc = Conflict(str(exc))
        return super().handle_exception(exc)


class ReservationListCreateView(ReservationAPIView):
    def get_authenticators(self):
        # Генератор схемы вызывает этот метод до установки request.
        if getattr(self.request, "method", None) in ("POST", "OPTIONS"):
            return []
        return super().get_authenticators()

    def get_permissions(self):
        if self.request.method in ("POST", "OPTIONS"):
            return [AllowAny()]
        return super().get_permissions()

    @extend_schema(
        summary="Получить список бронирований",
        description="Доступно владельцу и администратору.",
        responses={200: ReservationSerializer(many=True), **AUTH_ERRORS},
    )
    def get(self, request):
        reservations = Reservation.objects.all()
        return Response(ReservationSerializer(reservations, many=True).data)

    @extend_schema(
        summary="Отправить заявку на бронирование",
        description=(
            "Доступно гостям. Заявка получает статус pending. "
            "Стол закрепляется на указанное время после подтверждения."
        ),
        auth=[],
        request=ReservationRequestSerializer,
        responses={
            201: ReservationSerializer,
            400: OpenApiResponse(
                response=ReservationValidationErrorSerializer,
                description="Некорректные данные, время или вместимость стола.",
            ),
            409: OpenApiResponse(
                response=ReservationErrorSerializer,
                description="Стол уже забронирован на это время.",
            ),
        },
    )
    def post(self, request):
        serializer = ReservationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reservation = request_reservation(**serializer.validated_data)
        return Response(
            ReservationSerializer(reservation).data,
            status=status.HTTP_201_CREATED,
        )


class ConfirmReservationView(ReservationAPIView):
    @extend_schema(
        summary="Подтвердить бронирование",
        description="Доступно владельцу и администратору.",
        request=None,
        responses={
            200: ReservationSerializer,
            404: RESERVATION_NOT_FOUND,
            409: OpenApiResponse(
                response=ReservationErrorSerializer,
                description=(
                    "Подтверждению мешает статус, истёкший или занятый интервал. "
                    "Если интервал начался, стол должен быть свободен от заказов."
                ),
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request, reservation_id):
        reservation = confirm_reservation(reservation_id)
        return Response(ReservationSerializer(reservation).data)


class CancelReservationView(ReservationAPIView):
    @extend_schema(
        summary="Отменить бронирование",
        description=(
            "Доступно владельцу и администратору. Если гости уже заняли стол, "
            "отмена освобождает его при отсутствии действующих заказов."
        ),
        request=None,
        responses={
            200: ReservationSerializer,
            404: RESERVATION_NOT_FOUND,
            409: OpenApiResponse(
                response=ReservationErrorSerializer,
                description="Статус или действующие заказы мешают отмене бронирования.",
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request, reservation_id):
        reservation = cancel_reservation(reservation_id)
        return Response(ReservationSerializer(reservation).data)


class SeatReservationView(ReservationAPIView):
    @extend_schema(
        summary="Занять стол по бронированию",
        description=(
            "Доступно владельцу и администратору. Гостей можно усадить в течение "
            "подтверждённого интервала. Если ответственного официанта ещё нет, "
            "сервер выбирает наименее загруженного официанта открытой смены. "
            "Уже назначенный сотрудник должен быть активным официантом этой смены."
        ),
        request=None,
        responses={
            200: ReservationSerializer,
            404: OpenApiResponse(
                response=ReservationErrorSerializer,
                description="Бронирование или открытая смена не найдены.",
            ),
            409: OpenApiResponse(
                response=ReservationErrorSerializer,
                description=(
                    "Гостей нельзя усадить. Проверьте бронирование, стол и назначение."
                ),
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request, reservation_id):
        reservation = seat_reservation(reservation_id)
        return Response(ReservationSerializer(reservation).data)
