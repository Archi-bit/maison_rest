from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.orders.models import CLOSED_ORDER_STATUSES, Order, OrderItem
from apps.reservations.models import Reservation
from apps.shifts.models import Shift, TableAssignment
from apps.shifts.serializers import (
    AddShiftEmployeeSerializer,
    AssignTableSerializer,
    AutoAssignTableSerializer,
    ClosedShiftSerializer,
    CloseShiftSerializer,
    ReassignTableSerializer,
    ServiceTableSerializer,
    ShiftEmployeeSerializer,
    ShiftSerializer,
    TableAssignmentSerializer,
    WaiterWorkloadSerializer,
)
from apps.shifts.services import (
    MANAGER_ROLES,
    ShiftConflict,
    add_shift_employee,
    assign_table,
    close_shift,
    get_current_shift,
    open_shift,
    reassign_table,
    waiter_workload,
)
from apps.staff.models import EmployeeProfile
from apps.staff.permissions import IsEmployee
from config.schema import (
    DetailErrorSerializer, JWTErrorSerializer, VALIDATION_ERROR_SCHEMA,
)


AUTH_ERRORS = {
    401: OpenApiResponse(JWTErrorSerializer, "Требуется действующий Bearer JWT."),
    403: OpenApiResponse(DetailErrorSerializer, "У сотрудника нет доступа к операции."),
}
CURRENT_SHIFT_ERRORS = {
    **AUTH_ERRORS,
    404: OpenApiResponse(DetailErrorSerializer, "Открытой смены нет."),
}


def _visible_assignments(shift, employee):
    assignments = shift.table_assignments.filter(
        ended_at__isnull=True
    ).select_related("table", "waiter__user")
    if employee.role == EmployeeProfile.Role.WAITER:
        assignments = assignments.filter(waiter=employee)
    return assignments


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "shift_conflict"


@extend_schema(tags=["Рабочие смены"])
class ShiftAPIView(APIView):
    permission_classes = [IsEmployee]

    @property
    def allowed_employee_roles(self):
        if self.request.method in SAFE_METHODS:
            return EmployeeProfile.Role.values
        return MANAGER_ROLES

    def handle_exception(self, exc):
        if isinstance(exc, Shift.DoesNotExist):
            exc = NotFound("Открытой рабочей смены нет.")
        elif isinstance(exc, TableAssignment.DoesNotExist):
            exc = NotFound("Стол не закреплён в текущей смене.")
        elif isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict)
        elif isinstance(exc, ShiftConflict):
            exc = Conflict(str(exc))
        return super().handle_exception(exc)


class OpenShiftView(ShiftAPIView):
    @extend_schema(
        summary="Открыть рабочую смену",
        description="Доступно владельцу и администратору.",
        request=None,
        responses={
            201: ShiftSerializer,
            **AUTH_ERRORS,
            409: OpenApiResponse(DetailErrorSerializer, "Рабочая смена уже открыта."),
        },
    )
    def post(self, request):
        shift = open_shift(request.user.employee_profile)
        return Response(
            ShiftSerializer(shift).data, status=status.HTTP_201_CREATED
        )
    

class CurrentShiftView(ShiftAPIView):
    @extend_schema(
        summary="Получить текущую рабочую смену",
        description="Доступно активным сотрудникам.",
        responses={200: ShiftSerializer, **CURRENT_SHIFT_ERRORS},
    )
    def get(self, request):
        return Response(ShiftSerializer(get_current_shift()).data)


class CloseCurrentShiftView(ShiftAPIView):
    @extend_schema(
        summary="Закрыть текущую рабочую смену",
        description=(
            "Доступно владельцу и администратору после завершения всех "
            "действующих заказов и обслуживания по бронированиям. "
            "ID защищает следующую смену при повторе."
        ),
        request=CloseShiftSerializer,
        responses={
            200: ClosedShiftSerializer,
            400: OpenApiResponse(VALIDATION_ERROR_SCHEMA, "Укажите ID текущей смены."),
            404: OpenApiResponse(DetailErrorSerializer, "Рабочая смена не найдена."),
            409: OpenApiResponse(
                DetailErrorSerializer, "Смена уже закрыта или обслуживание продолжается."
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request):
        serializer = CloseShiftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            shift = close_shift(
                closed_by=request.user.employee_profile,
                **serializer.validated_data,
            )
        except Shift.DoesNotExist:
            raise NotFound("Рабочая смена не найдена.") from None
        return Response(ClosedShiftSerializer(shift).data)


class ClosedShiftView(ShiftAPIView):
    allowed_employee_roles = MANAGER_ROLES

    @extend_schema(
        summary="Получить данные закрытой смены",
        description="Доступно владельцу и администратору.",
        responses={
            200: ClosedShiftSerializer,
            404: OpenApiResponse(DetailErrorSerializer, "Закрытая смена не найдена."),
            **AUTH_ERRORS,
        },
    )
    def get(self, request, shift_id):
        shift = Shift.objects.filter(
            pk=shift_id, status=Shift.Status.CLOSED
        ).first()
        if shift is None:
            raise NotFound("Закрытая смена не найдена.")
        return Response(ClosedShiftSerializer(shift).data)


class ShiftEmployeesView(ShiftAPIView):
    @extend_schema(
        summary="Получить участников текущей смены",
        description="Доступно активным сотрудникам.",
        responses={
            200: ShiftEmployeeSerializer(many=True), **CURRENT_SHIFT_ERRORS
        },
    )
    def get(self, request):
        participants = get_current_shift().employees.select_related(
            "employee__user"
        ).order_by("pk")
        return Response(ShiftEmployeeSerializer(participants, many=True).data)

    @extend_schema(
        summary="Добавить сотрудника в текущую смену",
        description="Доступно владельцу и администратору.",
        request=AddShiftEmployeeSerializer,
        responses={
            201: ShiftEmployeeSerializer,
            400: OpenApiResponse(
                VALIDATION_ERROR_SCHEMA, "Укажите ID активного сотрудника."
            ),
            **CURRENT_SHIFT_ERRORS,
            409: OpenApiResponse(
                DetailErrorSerializer, "Сотрудник уже участвует в смене."
            ),
        },
    )
    def post(self, request):
        serializer = AddShiftEmployeeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        participant = add_shift_employee(**serializer.validated_data)
        return Response(
            ShiftEmployeeSerializer(participant).data,
            status=status.HTTP_201_CREATED,
        )


class TableAssignmentsView(ShiftAPIView):
    @extend_schema(
        summary="Получить закреплённые столы текущей смены",
        description=(
            "Доступно активным сотрудникам. Официант видит свои назначения."
        ),
        responses={
            200: TableAssignmentSerializer(many=True), **CURRENT_SHIFT_ERRORS
        },
    )
    def get(self, request):
        assignments = _visible_assignments(
            get_current_shift(), request.user.employee_profile
        ).order_by("pk")
        return Response(TableAssignmentSerializer(assignments, many=True).data)

    @extend_schema(
        summary="Закрепить стол за официантом",
        description=(
            "Доступно владельцу и администратору. "
            "Официант должен быть активным участником текущей смены."
        ),
        request=AssignTableSerializer,
        responses={
            201: TableAssignmentSerializer,
            400: OpenApiResponse(
                VALIDATION_ERROR_SCHEMA, "Укажите ID стола и официанта из текущей смены."
            ),
            **CURRENT_SHIFT_ERRORS,
            409: OpenApiResponse(
                DetailErrorSerializer, "Стол уже закреплён в текущей смене."
            ),
        },
    )
    def post(self, request):
        serializer = AssignTableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_table(**serializer.validated_data)
        return Response(
            TableAssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["Обслуживание столов"])
class MyTablesView(ShiftAPIView):
    allowed_employee_roles = (*MANAGER_ROLES, EmployeeProfile.Role.WAITER)

    @extend_schema(
        summary="Получить закреплённые столы и состояние обслуживания",
        description=(
            "Официант видит свои столы, владелец и администратор — все столы "
            "текущей смены с назначениями. Статус assigned означает, что стол "
            "закреплён, occupied — что у него есть активный заказ или гости "
            "заняли его по бронированию. "
            "Вместимость равна null, если её ещё не указали."
        ),
        responses={
            200: ServiceTableSerializer(many=True), **CURRENT_SHIFT_ERRORS,
        },
    )
    @transaction.atomic
    def get(self, request):
        # Назначения, заказы и позиции читаются отдельными запросами.
        shift = get_current_shift(lock=True)
        active_orders = (
            Order.objects.filter(shift=shift)
            .exclude(status__in=CLOSED_ORDER_STATUSES)
            .order_by("pk")
            .prefetch_related(
                Prefetch(
                    "items", queryset=OrderItem.objects.select_related("dish")
                )
            )
        )
        assignments = (
            _visible_assignments(shift, request.user.employee_profile)
            .annotate(has_seated_reservation=Exists(shift.reservations.filter(
                table_id=OuterRef("table_id"), status=Reservation.Status.SEATED,
            )))
            .order_by("table__number")
            .prefetch_related(Prefetch(
                "table__order_set", queryset=active_orders,
                to_attr="active_orders",
            ))
        )
        return Response(ServiceTableSerializer(assignments, many=True).data)


@extend_schema(tags=["Обслуживание столов"])
class WaiterWorkloadView(ShiftAPIView):
    allowed_employee_roles = MANAGER_ROLES

    @extend_schema(
        summary="Получить текущую нагрузку официантов",
        description=(
            "Доступно владельцу и администратору. Нагрузка равна числу "
            "закреплений в открытой смене. Список отсортирован по нагрузке "
            "и ID профиля."
        ),
        responses={
            200: WaiterWorkloadSerializer(many=True), **CURRENT_SHIFT_ERRORS,
        },
    )
    def get(self, request):
        waiters = waiter_workload(get_current_shift())
        return Response(WaiterWorkloadSerializer(waiters, many=True).data)


@extend_schema(tags=["Обслуживание столов"])
class AutoAssignTableView(ShiftAPIView):
    allowed_employee_roles = MANAGER_ROLES

    @extend_schema(
        summary="Автоматически назначить официанта столу",
        description=(
            "Доступно владельцу и администратору. Выбирает активного участника "
            "смены с ролью официанта и наименьшей нагрузкой. При равной "
            "нагрузке выбирает сотрудника с меньшим ID профиля."
        ),
        request=AutoAssignTableSerializer,
        responses={
            201: TableAssignmentSerializer,
            400: OpenApiResponse(VALIDATION_ERROR_SCHEMA, "Укажите ID существующего стола."),
            409: OpenApiResponse(
                DetailErrorSerializer, "Стол уже закреплён или в смене нет официантов."
            ),
            **CURRENT_SHIFT_ERRORS,
        },
    )
    def post(self, request):
        serializer = AutoAssignTableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_table(**serializer.validated_data)
        return Response(
            TableAssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["Обслуживание столов"])
class ReassignTableView(ShiftAPIView):
    allowed_employee_roles = MANAGER_ROLES

    @extend_schema(
        summary="Передать стол другому официанту",
        description=(
            "Доступно владельцу и администратору. Новый официант должен "
            "участвовать в смене и быть активным. Вместе со столом "
            "ему передаются активные заказы."
        ),
        request=ReassignTableSerializer,
        responses={
            200: TableAssignmentSerializer,
            400: OpenApiResponse(
                VALIDATION_ERROR_SCHEMA, "Укажите ID активного официанта текущей смены."
            ),
            **AUTH_ERRORS,
            404: OpenApiResponse(DetailErrorSerializer, "Нет открытой смены или назначения."),
            409: OpenApiResponse(
                DetailErrorSerializer, "Стол уже закреплён за этим официантом."
            ),
        },
    )
    def patch(self, request, table_id):
        serializer = ReassignTableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = reassign_table(table_id, **serializer.validated_data)
        return Response(TableAssignmentSerializer(assignment).data)
