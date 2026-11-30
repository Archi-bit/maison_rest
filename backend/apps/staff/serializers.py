from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.tokens import RefreshToken

from apps.staff.models import EmployeeProfile
from apps.staff.services import reset_staff_password


class EmployeeProfileSerializer(serializers.ModelSerializer):
    first_name = serializers.CharField(
        source="user.first_name", read_only=True
    )
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = EmployeeProfile
        fields = ("id", "first_name", "last_name", "username", "role")
        read_only_fields = fields


class StaffLoginSerializer(TokenObtainPairSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"].trim_whitespace = False


class StaffRefreshToken(RefreshToken):
    def verify(self):
        super().verify()
        # Simple JWT 5.5.1 checks password changes on access but not on refresh.
        JWTAuthentication().get_user(self)


class StaffTokenRefreshSerializer(TokenRefreshSerializer):
    token_class = StaffRefreshToken

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except get_user_model().DoesNotExist as exc:
            # Simple JWT looks up the account even if it has been deleted.
            raise AuthenticationFailed(
                self.error_messages["no_active_account"], "no_active_account"
            ) from exc


class StaffPasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254, write_only=True)


class StaffPasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.RegexField(
        r"\A[A-Za-z0-9_-]+\Z", max_length=32, write_only=True
    )
    token = serializers.CharField(max_length=128, write_only=True)
    new_password = serializers.CharField(
        trim_whitespace=False,
        max_length=4096,
        write_only=True,
        style={"input_type": "password"},
    )
    new_password_confirm = serializers.CharField(
        trim_whitespace=False,
        max_length=4096,
        write_only=True,
        style={"input_type": "password"},
    )

    def validate(self, attrs):
        if not attrs["new_password"].strip():
            raise serializers.ValidationError({"new_password": "Введите новый пароль."})
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError({
                "new_password_confirm": "Пароли должны совпадать.",
            })
        return attrs

    def save(self):
        try:
            changed = reset_staff_password(
                self.validated_data["uid"],
                self.validated_data["token"],
                self.validated_data["new_password"],
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "new_password": exc.messages,
            }) from exc
        if not changed:
            raise serializers.ValidationError({
                "token": "Ссылка восстановления недействительна или устарела.",
            })


class StaffPasswordResetResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
