from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.catalog.models import Category, Dish
from apps.catalog.serializers import (
    CategorySerializer,
    DishFilterErrorsSerializer,
    DishFiltersSerializer,
    DishSerializer,
)
from config.schema import DetailErrorSerializer


@extend_schema(
    tags=["Каталог"],
    summary="Список категорий блюд",
    responses=CategorySerializer(many=True),
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def category_list(request):
    categories = Category.objects.order_by("name", "pk")
    return Response(CategorySerializer(categories, many=True).data)


@extend_schema(
    tags=["Каталог"],
    summary="Список доступных блюд",
    parameters=[DishFiltersSerializer],
    responses={
        200: DishSerializer(many=True),
        400: OpenApiResponse(
            DishFilterErrorsSerializer, "Некорректные параметры фильтрации."
        ),
    },
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def dish_list(request):
    filters = DishFiltersSerializer(data=request.query_params.dict())
    filters.is_valid(raise_exception=True)

    dishes = Dish.objects.filter(is_available=True).order_by("name", "pk")
    search = filters.validated_data.get("search")
    category_id = filters.validated_data.get("category_id")
    if search:
        dishes = dishes.filter(name__icontains=search)
    if category_id is not None:
        dishes = dishes.filter(category_id=category_id)
    return Response(DishSerializer(dishes, many=True).data)


@extend_schema(
    tags=["Каталог"],
    summary="Получить доступное блюдо",
    responses={
        200: DishSerializer,
        404: OpenApiResponse(DetailErrorSerializer, "Блюдо не найдено или недоступно."),
    },
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def dish_detail(request, dish_id):
    dish = get_object_or_404(Dish, pk=dish_id, is_available=True)
    return Response(DishSerializer(dish).data)
