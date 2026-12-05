from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.shifts.models import Shift
from apps.shifts.serializers import (
    AddShiftEmployeeSerializer,
    AssignTableSerializer,
    ShiftEmployeeSerializer,
    ShiftSerializer,
    TableAssignmentSerializer,
)
from apps.shifts.services import (
    ShiftConflict,
    add_shift_employee,
    assign_table,
    get_current_shift,
    open_shift,
)
from apps.staff.models import EmployeeProfile
from apps.staff.permissions import IsEmployee


AUTH_ERRORS = {
    401: OpenApiResponse(description="Требуется действующий Bearer JWT."),
    403: OpenApiResponse(description="У сотрудника нет доступа к операции."),
}
CURRENT_SHIFT_ERRORS = {
    **AUTH_ERRORS,
    404: OpenApiResponse(description="Открытой смены нет."),
}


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
        return (EmployeeProfile.Role.OWNER, EmployeeProfile.Role.ADMIN)

    def handle_exception(self, exc):
        if isinstance(exc, Shift.DoesNotExist):
            exc = NotFound("Открытой рабочей смены нет.")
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
            409: OpenApiResponse(description="Рабочая смена уже открыта."),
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
                description="Укажите ID активного сотрудника."
            ),
            **CURRENT_SHIFT_ERRORS,
            409: OpenApiResponse(
                description="Сотрудник уже участвует в смене."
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
        description="Доступно активным сотрудникам.",
        responses={
            200: TableAssignmentSerializer(many=True), **CURRENT_SHIFT_ERRORS
        },
    )
    def get(self, request):
        assignments = get_current_shift().table_assignments.select_related(
            "table", "waiter__user"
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
                description="Укажите ID стола и официанта из текущей смены."
            ),
            **CURRENT_SHIFT_ERRORS,
            409: OpenApiResponse(
                description="Стол уже закреплён в текущей смене."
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
