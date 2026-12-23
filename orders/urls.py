from django.urls import path
from . import views

urlpatterns = [
    path("preview", views.preview),
    path("orders", views.order_collection),
    path("orders/<uuid:order_id>", views.order_detail),
    path("orders/<uuid:order_id>/advance", views.advance_order),
]
