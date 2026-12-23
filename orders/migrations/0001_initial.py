import uuid
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="Order", fields=[
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("idempotency_key", models.CharField(max_length=128, unique=True)),
            ("request_hash", models.CharField(max_length=64)),
            ("status", models.CharField(choices=[("not_started", "Not Started"), ("started", "Started"), ("ready", "Ready for Pickup"), ("delivered", "Delivered"), ("cancelled", "Cancelled")], default="not_started", max_length=20)),
            ("version", models.PositiveIntegerField(default=1)),
            ("promo_code", models.CharField(blank=True, max_length=32)),
            ("tip_mode", models.CharField(blank=True, max_length=16)),
            ("tip_value", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
            ("subtotal_cents", models.PositiveIntegerField()),
            ("discount_cents", models.PositiveIntegerField()),
            ("tax_cents", models.PositiveIntegerField()),
            ("tip_cents", models.PositiveIntegerField()),
            ("total_cents", models.PositiveIntegerField()),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
        ]),
        migrations.CreateModel(name="LineItem", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("size", models.CharField(max_length=32)),
            ("quantity", models.PositiveIntegerField()),
            ("toppings", models.JSONField(default=list)),
            ("order", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="items", to="orders.order")),
        ]),
    ]
