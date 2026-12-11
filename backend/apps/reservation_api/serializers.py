from rest_framework import serializers

from apps.reservations.models import Reservation, Table


class ReservationTableSerializer(serializers.ModelSerializer):
    class Meta:
        model = Table
        fields = ("id", "number", "capacity")
        read_only_fields = fields


class ReservationRequestSerializer(serializers.Serializer):
    table_id = serializers.IntegerField(min_value=1)
    guest_name = serializers.CharField(max_length=120)
    party_size = serializers.IntegerField(min_value=1, max_value=2_147_483_647)
    starts_at = serializers.DateTimeField(
        help_text="Начало бронирования в ISO 8601."
    )
    ends_at = serializers.DateTimeField(
        help_text="Окончание бронирования в ISO 8601."
    )


class ReservationSerializer(serializers.ModelSerializer):
    table_id = serializers.IntegerField(read_only=True)
    shift_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Reservation
        fields = (
            "id", "table_id", "guest_name", "party_size",
            "starts_at", "ends_at", "status", "shift_id",
        )
        read_only_fields = fields


class ReservationErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class ReservationValidationErrorSerializer(serializers.Serializer):
    detail = serializers.CharField(required=False)
    non_field_errors = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    table_id = serializers.ListField(child=serializers.CharField(), required=False)
    guest_name = serializers.ListField(child=serializers.CharField(), required=False)
    party_size = serializers.ListField(child=serializers.CharField(), required=False)
    starts_at = serializers.ListField(child=serializers.CharField(), required=False)
    ends_at = serializers.ListField(child=serializers.CharField(), required=False)
