from django.urls import path
from operations import views

urlpatterns = [
    path("health/", views.health),
    path("api/products/", views.ProductList.as_view()),
    path("api/products/<int:pk>/restock/", views.Restock.as_view()),
    path("api/orders/", views.OrderList.as_view()),
    path("api/orders/<int:pk>/", views.OrderDetail.as_view()),
    path("api/orders/<int:pk>/cancel/", views.CancelOrder.as_view()),
    path("api/analytics/", views.Analytics.as_view()),
]
