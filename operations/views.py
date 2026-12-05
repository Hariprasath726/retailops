from django.db import connection
from django.db.models import Count, DecimalField, F, Sum
from django.http import JsonResponse
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import Order, Product, SalesFact
from .serializers import OrderInput, OrderSerializer, ProductSerializer, RestockInput
from .services import cancel_order, create_order, restock


def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:
        return JsonResponse({"status": "unavailable"}, status=503)


class ProductList(generics.ListCreateAPIView):
    serializer_class = ProductSerializer

    def get_queryset(self):
        query = Product.objects.filter(owner=self.request.user).order_by("sku")
        if search := self.request.query_params.get("search"):
            query = query.filter(sku__icontains=search)
        return query


class Restock(APIView):
    def post(self, request, pk):
        data = RestockInput(data=request.data)
        data.is_valid(raise_exception=True)
        product = restock(request.user, pk, data.validated_data["quantity"])
        return Response(ProductSerializer(product).data)


class OrderList(generics.ListAPIView):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user).prefetch_related("items__product").order_by("-id")

    def post(self, request):
        data = OrderInput(data=request.data)
        data.is_valid(raise_exception=True)
        order, created = create_order(request.user, request.headers.get("Idempotency-Key"), data.validated_data["items"])
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class OrderDetail(generics.RetrieveAPIView):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user).prefetch_related("items__product")


class CancelOrder(APIView):
    def post(self, request, pk):
        return Response(OrderSerializer(cancel_order(request.user, pk)).data)


class Analytics(APIView):
    def get(self, request):
        result = SalesFact.objects.filter(owner=request.user, status="confirmed").aggregate(
            lines=Count("pk"), revenue=Sum(F("quantity") * F("unit_price"),
                                         output_field=DecimalField(max_digits=20, decimal_places=2)))
        return Response({"confirmed_sales_lines": result["lines"], "revenue": f"{result['revenue'] or 0:.2f}"})
