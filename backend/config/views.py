from django.http import JsonResponse
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


def health(request):
    return JsonResponse({"status": "ok", "project": "MAISON Restaurant"})


@extend_schema(
    tags=["Проверка API"],
    summary="Проверить доступность API",
    description="Проверяет HTTP-ответ приложения без обращения к PostgreSQL.",
    responses=inline_serializer(
        name="HealthResponse",
        fields={
            "status": serializers.CharField(),
            "project": serializers.CharField(),
        },
    )
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def api_health(request):
    return Response({"status": "ok", "project": "MAISON Restaurant"})
