from django.core.cache import caches
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.generics import GenericAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)

from apps.staff.models import EmployeeProfile
from apps.staff.permissions import IsEmployee
from apps.staff.serializers import (
    EmployeeProfileSerializer,
    StaffLoginSerializer,
    StaffPasswordResetConfirmSerializer,
    StaffPasswordResetResponseSerializer,
    StaffPasswordResetSerializer,
    StaffTokenRefreshSerializer,
)
from apps.staff.services import send_staff_password_reset
from config.schema import (
    DetailErrorSerializer, JWTErrorSerializer, VALIDATION_ERROR_SCHEMA,
)


@extend_schema(
    tags=["Сотрудники"],
    summary="Вход сотрудника",
    description="Выдаёт access и refresh для активной учётной записи сотрудника.",
    request=TokenObtainPairSerializer,
    responses={
        200: TokenObtainPairSerializer,
        400: OpenApiResponse(VALIDATION_ERROR_SCHEMA, "Не передан логин или пароль."),
        401: OpenApiResponse(JWTErrorSerializer, "Вход отклонён."),
    },
)
@method_decorator(never_cache, name="dispatch")
class StaffLoginView(TokenObtainPairView):
    serializer_class = StaffLoginSerializer


@extend_schema(
    tags=["Сотрудники"],
    summary="Обновление access-токена",
    description="Принимает refresh-токен и возвращает новый access-токен.",
    request=TokenRefreshSerializer,
    responses={
        200: TokenRefreshSerializer,
        400: OpenApiResponse(VALIDATION_ERROR_SCHEMA, "Не передан refresh-токен."),
        401: OpenApiResponse(JWTErrorSerializer, "Обновление токена отклонено."),
    },
)
@method_decorator(never_cache, name="dispatch")
class StaffTokenRefreshView(TokenRefreshView):
    serializer_class = StaffTokenRefreshSerializer


@extend_schema(
    tags=["Сотрудники"],
    summary="Профиль текущего сотрудника",
    responses={
        200: EmployeeProfileSerializer,
        401: OpenApiResponse(
            JWTErrorSerializer,
            description="Требуется действующий JWT и активная учётная запись."
        ),
        403: OpenApiResponse(
            DetailErrorSerializer,
            description="Требуется профиль сотрудника с допустимой ролью."
        ),
    },
)
@method_decorator(never_cache, name="dispatch")
class StaffMeView(RetrieveAPIView):
    authentication_classes = (JWTAuthentication,)
    permission_classes = (IsAuthenticated, IsEmployee)
    allowed_employee_roles = EmployeeProfile.Role.values
    serializer_class = EmployeeProfileSerializer

    def get_object(self):
        return self.request.user.employee_profile


class StaffPasswordResetThrottle(ScopedRateThrottle):
    @property
    def cache(self):
        return caches["password_reset"]


@method_decorator(never_cache, name="dispatch")
class StaffPasswordResetBaseView(GenericAPIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (StaffPasswordResetThrottle,)


@extend_schema(
    tags=["Сотрудники"],
    summary="Запрос восстановления пароля",
    description="Ответ одинаков для всех корректных адресов электронной почты.",
    responses={
        200: StaffPasswordResetResponseSerializer,
        400: OpenApiResponse(
            VALIDATION_ERROR_SCHEMA, "Поле email отсутствует или некорректно."
        ),
        429: OpenApiResponse(DetailErrorSerializer, "Превышен лимит запросов с IP-адреса."),
    },
)
class StaffPasswordResetView(StaffPasswordResetBaseView):
    serializer_class = StaffPasswordResetSerializer
    throttle_scope = "staff_password_reset"

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        send_staff_password_reset(serializer.validated_data["email"])
        return Response({
            "detail": "Если адрес подходит для восстановления, мы отправим письмо.",
        })


@extend_schema(
    tags=["Сотрудники"],
    summary="Установка нового пароля",
    description="Передайте uid и token из письма, новый пароль и его подтверждение.",
    responses={
        200: StaffPasswordResetResponseSerializer,
        400: OpenApiResponse(
            VALIDATION_ERROR_SCHEMA,
            description="Ошибка в полях запроса, пароле или сроке действия ссылки."
        ),
        429: OpenApiResponse(DetailErrorSerializer, "Превышен лимит запросов с IP-адреса."),
    },
)
class StaffPasswordResetConfirmView(StaffPasswordResetBaseView):
    serializer_class = StaffPasswordResetConfirmSerializer
    throttle_scope = "staff_password_reset_confirm"

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": "Пароль изменён."})
