from rest_framework import serializers

from apps.catalog.models import Category, Dish


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name")


class DishSerializer(serializers.ModelSerializer):
    category_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Dish
        fields = ("id", "name", "price", "category_id", "kitchen_station")


class DishFiltersSerializer(serializers.Serializer):
    search = serializers.CharField(
        required=False, max_length=255, allow_blank=True,
        help_text="Часть названия блюда без учёта регистра.",
    )
    category_id = serializers.IntegerField(
        required=False, min_value=1, max_value=2**63 - 1,
        help_text="ID категории из списка категорий.",
    )


class DishFilterErrorsSerializer(serializers.Serializer):
    search = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    category_id = serializers.ListField(
        child=serializers.CharField(), required=False
    )
