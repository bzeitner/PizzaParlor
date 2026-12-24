import uuid
from django.db import models

class OrderStatus(models.TextChoices):
    NOT_STARTED = "not_started", "Not Started"
    STARTED = "started", "Started"
    READY = "ready", "Ready for Pickup"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"

class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    idempotency_key = models.CharField(max_length=128, unique=True)
    request_hash = models.CharField(max_length=64)  # body of the original submission, for retries
    content_hash = models.CharField(max_length=64, default="")  # current contents, for update retries
    last_update_from_version = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=OrderStatus.choices, default=OrderStatus.NOT_STARTED)
    version = models.PositiveIntegerField(default=1)
    promo_codes = models.JSONField(default=list)
    tip_mode = models.CharField(max_length=16, blank=True)
    tip_value = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal_cents = models.PositiveIntegerField()
    discount_cents = models.PositiveIntegerField()
    tax_cents = models.PositiveIntegerField()
    tip_cents = models.PositiveIntegerField()
    total_cents = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class LineItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE)
    size = models.CharField(max_length=32)
    quantity = models.PositiveIntegerField()
    toppings = models.JSONField(default=list)

