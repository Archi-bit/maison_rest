from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Prefetch, prefetch_related_objects
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, mixins, status
from rest_framework.exceptions import (
    APIException, NotFound, PermissionDenied, ValidationError,
)
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.orders.models import Order, OrderItem, Payment, PreparationStatus
from apps.orders.serializers import (
    AddOrderItemSerializer,
    CreateOrderSerializer,
    EditOrderItemSerializer,
    EditOrderSerializer,
    KitchenItemSerializer,
    KitchenQueueFiltersSerializer,
    OrderDetailSerializer,
    OrderErrorSerializer,
    OrderFiltersSerializer,
    OrderItemSerializer,
    OrderPaymentStatusSerializer,
    OrderSerializer,
    PaymentSerializer,
    RegisterPaymentSerializer,
    ServedItemSerializer,
)
from apps.orders.services import (
    MANAGER_ROLES,
    OrderAccessDenied,
    OrderConflict,
    add_order_item,
    change_preparation_status,
    complete_order,
    create_order,
    delete_order_item,
    kitchen_queue,
    orders_for_employee,
    ready_items_for_employee,
    register_payment,
    send_order_to_kitchen,
    serve_order_item,
    update_order,
    update_order_item,
)
from apps.staff.models import EmployeeProfile
from apps.staff.permissions import IsEmployee
from config.schema import JWTErrorSerializer, VALIDATION_ERROR_SCHEMA


AUTH_ERRORS = {
    401: OpenApiResponse(JWTErrorSerializer, "Требуется Bearer JWT."),
    403: OpenApiResponse(OrderErrorSerializer, "Недостаточно прав."),
}
INVALID_REQUEST = OpenApiResponse(
    VALIDATION_ERROR_SCHEMA, "Ошибки валидации с указанием полей."
)
NOT_FOUND = OpenApiResponse(
    OrderErrorSerializer, "Заказ или позиция не найдены."
)
EDIT_CONFLICT = OpenApiResponse(
    OrderErrorSerializer,
    "Заказ оплачен, подан, завершён, отменён или относится к закрытой смене.",
)
ITEM_EDIT_CONFLICT = OpenApiResponse(
    OrderErrorSerializer,
    "Заказ закрыт для редактирования или блюдо уже вышло из ожидания.",
)
PREPARATION_CONFLICT = OpenApiResponse(
    OrderErrorSerializer, "Переход невозможен для текущего состояния позиции."
)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "order_conflict"


class OrderPagination(PageNumberPagination):
    page_size = 20


@extend_schema(tags=["Заказы"])
class OrderAPIView(generics.GenericAPIView):
    permission_classes = [IsEmployee]
    allowed_employee_roles = (*MANAGER_ROLES, EmployeeProfile.Role.WAITER)

    def get_queryset(self):
        employee = getattr(self.request.user, "employee_profile", None)
        if employee is None:
            return Order.objects.none()
        return orders_for_employee(employee)

    def handle_exception(self, exc):
        if isinstance(exc, Order.DoesNotExist):
            exc = NotFound("Заказ не найден.")
        elif isinstance(exc, OrderItem.DoesNotExist):
            exc = NotFound("Позиция не найдена в этом заказе.")
        elif isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict)
        elif isinstance(exc, OrderAccessDenied):
            exc = PermissionDenied(str(exc))
        elif isinstance(exc, OrderConflict):
            exc = Conflict(str(exc))
        return super().handle_exception(exc)


class OrderListView(mixins.ListModelMixin, OrderAPIView):
    serializer_class = OrderSerializer
    pagination_class = OrderPagination

    def filter_queryset(self, queryset):
        filters = OrderFiltersSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return queryset.filter(**filters.validated_data).order_by("-pk")

    @extend_schema(
        summary="Получить список заказов",
        description="Официанту доступны заказы закреплённых за ним столов.",
        parameters=[OrderFiltersSerializer],
        responses={
            200: OrderSerializer(many=True),
            400: INVALID_REQUEST,
            404: OpenApiResponse(OrderErrorSerializer, "Страница не найдена."),
            **AUTH_ERRORS,
        },
    )
    def get(self, request):
        return self.list(request)

    @extend_schema(
        summary="Создать заказ",
        description=(
            "Заказ создаётся в открытой смене. Официант может создать заказ "
            "для закреплённого за ним стола. При действующей подтверждённой "
            "брони сначала отметьте посадку гостей."
        ),
        request=CreateOrderSerializer,
        responses={
            201: OrderSerializer,
            400: INVALID_REQUEST,
            409: OpenApiResponse(
                OrderErrorSerializer,
                "Нет открытой смены или гости по текущей брони ещё не заняли стол.",
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request):
        serializer = CreateOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = create_order(
            request.user.employee_profile, **serializer.validated_data
        )
        return Response(
            OrderSerializer(order).data, status=status.HTTP_201_CREATED
        )


class OrderDetailAPIView(OrderAPIView):
    serializer_class = OrderDetailSerializer
    lookup_url_kwarg = "order_id"

    def detail_response(self, order):
        items = OrderItem.objects.select_related("dish")
        prefetch_related_objects([order], Prefetch("items", queryset=items))
        return Response(self.get_serializer(order).data)


class OrderDetailView(OrderDetailAPIView):
    @extend_schema(
        summary="Получить заказ с позициями",
        responses={200: OrderDetailSerializer, 404: NOT_FOUND, **AUTH_ERRORS},
    )
    @transaction.atomic
    def get(self, request, order_id):
        # Фиксируем состояние заказа до чтения его позиций.
        orders = self.get_queryset()
        order = orders.select_for_update().get(pk=order_id)
        # Пока запрос ждал блокировку, стол мог перейти к другому официанту.
        if (
            request.user.employee_profile.role == EmployeeProfile.Role.WAITER
            and not orders.filter(pk=order_id).exists()
        ):
            raise Order.DoesNotExist
        return self.detail_response(order)

    @extend_schema(
        summary="Изменить комментарий к заказу",
        request=EditOrderSerializer,
        responses={
            200: OrderDetailSerializer, 400: INVALID_REQUEST, 404: NOT_FOUND,
            409: EDIT_CONFLICT, **AUTH_ERRORS,
        },
    )
    @transaction.atomic
    def patch(self, request, order_id):
        serializer = EditOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = update_order(
            request.user.employee_profile, order_id,
            **serializer.validated_data,
        )
        return self.detail_response(order)


class OrderItemsView(OrderAPIView):
    @extend_schema(
        summary="Добавить блюдо в заказ",
        request=AddOrderItemSerializer,
        responses={
            201: OrderItemSerializer, 400: INVALID_REQUEST, 404: NOT_FOUND,
            409: EDIT_CONFLICT, **AUTH_ERRORS,
        },
    )
    def post(self, request, order_id):
        serializer = AddOrderItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = add_order_item(
            request.user.employee_profile, order_id,
            **serializer.validated_data,
        )
        return Response(
            OrderItemSerializer(item).data, status=status.HTTP_201_CREATED
        )


class OrderItemDetailView(OrderAPIView):
    @extend_schema(
        summary="Изменить количество блюда",
        request=EditOrderItemSerializer,
        responses={
            200: OrderItemSerializer, 400: INVALID_REQUEST, 404: NOT_FOUND,
            409: ITEM_EDIT_CONFLICT, **AUTH_ERRORS,
        },
    )
    def patch(self, request, order_id, item_id):
        serializer = EditOrderItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = update_order_item(
            request.user.employee_profile, order_id, item_id,
            **serializer.validated_data,
        )
        return Response(OrderItemSerializer(item).data)

    @extend_schema(
        summary="Удалить позицию из заказа",
        responses={
            204: None, 404: NOT_FOUND, 409: ITEM_EDIT_CONFLICT, **AUTH_ERRORS,
        },
    )
    def delete(self, request, order_id, item_id):
        delete_order_item(request.user.employee_profile, order_id, item_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["Оплата заказов"])
class OrderPaymentView(OrderAPIView):
    allowed_employee_roles = MANAGER_ROLES

    @extend_schema(
        summary="Получить сведения об оплате",
        description="Доступно владельцу и администратору.",
        responses={
            200: PaymentSerializer,
            404: OpenApiResponse(
                OrderErrorSerializer, "Заказ или оплата не найдены."
            ),
            **AUTH_ERRORS,
        },
    )
    def get(self, request, order_id):
        payment = Payment.objects.filter(order_id=order_id).first()
        if payment is None:
            raise NotFound("Заказ или оплата не найдены.")
        return Response(PaymentSerializer(payment).data)

    @extend_schema(
        summary="Зарегистрировать полную оплату заказа",
        description=(
            "Владелец или администратор указывает способ полученной оплаты. "
            "Сервер берёт сумму из итоговой стоимости заказа."
        ),
        request=RegisterPaymentSerializer,
        responses={
            201: PaymentSerializer, 400: INVALID_REQUEST, 404: NOT_FOUND,
            409: OpenApiResponse(
                OrderErrorSerializer,
                "Заказ оплачен, отменён, завершён, пуст, имеет нулевой итог "
                "или относится к закрытой смене.",
            ),
            **AUTH_ERRORS,
        },
    )
    def post(self, request, order_id):
        serializer = RegisterPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = register_payment(
            request.user.employee_profile, order_id, **serializer.validated_data
        )
        return Response(
            PaymentSerializer(payment).data, status=status.HTTP_201_CREATED
        )


@extend_schema(tags=["Оплата заказов"])
class OrderPaymentStatusView(OrderAPIView):
    @extend_schema(
        summary="Получить статус оплаты заказа",
        description="Официант может узнать статус оплаты доступного ему заказа.",
        responses={
            200: OrderPaymentStatusSerializer, 404: NOT_FOUND, **AUTH_ERRORS,
        },
    )
    def get(self, request, order_id):
        order = self.get_queryset().select_related("payment").get(pk=order_id)
        payment = getattr(order, "payment", None)
        payload = {
            "order_id": order.pk, "status": payment.status if payment else "unpaid",
        }
        return Response(OrderPaymentStatusSerializer(payload).data)


class CompleteOrderView(OrderDetailAPIView):
    @extend_schema(
        summary="Завершить обслуживание заказа",
        description=(
            "Владелец, администратор или официант закреплённого стола "
            "завершает заказ открытой смены после подачи и полной оплаты. "
            "Завершение последнего заказа освобождает стол и завершает бронь."
        ),
        request=None,
        responses={
            200: OrderDetailSerializer, 404: NOT_FOUND,
            409: OpenApiResponse(
                OrderErrorSerializer,
                "Заказ не оплачен, позиции не поданы, заказ или смена закрыты.",
            ),
            **AUTH_ERRORS,
        },
    )
    @transaction.atomic
    def post(self, request, order_id):
        order = complete_order(request.user.employee_profile, order_id)
        return self.detail_response(order)


class SendOrderToKitchenView(OrderDetailAPIView):
    @extend_schema(
        summary="Передать заказ на кухню",
        description="Каждая позиция попадает в очередь один раз.",
        request=None,
        responses={
            200: OrderDetailSerializer,
            404: NOT_FOUND,
            409: OpenApiResponse(
                OrderErrorSerializer,
                "Первая отправка пустого заказа или заказ закрыт для передачи.",
            ),
            **AUTH_ERRORS,
        },
    )
    @transaction.atomic
    def post(self, request, order_id):
        order = send_order_to_kitchen(request.user.employee_profile, order_id)
        return self.detail_response(order)


@extend_schema(tags=["Обслуживание столов"])
class ReadyItemsView(OrderAPIView):
    @extend_schema(
        summary="Получить позиции, готовые к подаче",
        description=(
            "Официант видит готовые позиции своих столов в открытой смене. "
            "Владелец и администратор видят все готовые позиции смены."
        ),
        responses={200: KitchenItemSerializer(many=True), **AUTH_ERRORS},
    )
    def get(self, request):
        items = ready_items_for_employee(request.user.employee_profile)
        return Response(KitchenItemSerializer(items, many=True).data)


@extend_schema(tags=["Обслуживание столов"])
class ServeOrderItemView(OrderAPIView):
    allowed_employee_roles = (EmployeeProfile.Role.WAITER,)

    @extend_schema(
        summary="Отметить позицию заказа поданной",
        description=(
            "Официант закреплённого стола переводит позицию из ready в served. "
            "После подачи всех активных позиций заказ получает статус served."
        ),
        request=None,
        responses={
            200: ServedItemSerializer, 404: NOT_FOUND,
            409: PREPARATION_CONFLICT, **AUTH_ERRORS,
        },
    )
    def post(self, request, order_id, item_id):
        item = serve_order_item(request.user.employee_profile, order_id, item_id)
        return Response(ServedItemSerializer(item).data)


@extend_schema(tags=["Кухня"])
class KitchenAPIView(OrderAPIView):
    allowed_employee_roles = (*MANAGER_ROLES, EmployeeProfile.Role.COOK)
    serializer_class = KitchenItemSerializer
    lookup_url_kwarg = "item_id"

    def get_queryset(self):
        return kitchen_queue()


class KitchenQueueView(KitchenAPIView):
    @extend_schema(
        summary="Получить кухонную очередь",
        description="Позиции отсортированы по времени поступления.",
        parameters=[KitchenQueueFiltersSerializer],
        responses={
            200: KitchenItemSerializer(many=True),
            400: INVALID_REQUEST,
            **AUTH_ERRORS,
        },
    )
    def get(self, request):
        filters = KitchenQueueFiltersSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        items = self.get_queryset().filter(**filters.validated_data)
        return Response(self.get_serializer(items, many=True).data)


class KitchenItemView(KitchenAPIView):
    @extend_schema(
        summary="Получить позицию кухонной очереди",
        responses={
            200: KitchenItemSerializer, 404: NOT_FOUND, **AUTH_ERRORS,
        },
    )
    def get(self, request, item_id):
        return Response(self.get_serializer(self.get_object()).data)


class KitchenStartView(KitchenAPIView):
    @extend_schema(
        summary="Начать приготовление блюда",
        description="Переводит позицию из pending в cooking.",
        request=None,
        responses={
            200: KitchenItemSerializer, 404: NOT_FOUND,
            409: PREPARATION_CONFLICT, **AUTH_ERRORS,
        },
    )
    def post(self, request, item_id):
        item = change_preparation_status(item_id, PreparationStatus.COOKING)
        return Response(self.get_serializer(item).data)


class KitchenReadyView(KitchenAPIView):
    @extend_schema(
        summary="Отметить блюдо готовым к подаче",
        description="Переводит позицию из cooking в ready.",
        request=None,
        responses={
            200: KitchenItemSerializer, 404: NOT_FOUND,
            409: PREPARATION_CONFLICT, **AUTH_ERRORS,
        },
    )
    def post(self, request, item_id):
        item = change_preparation_status(item_id, PreparationStatus.READY)
        return Response(self.get_serializer(item).data)
