from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0003_order_content_hash")]

    operations = [
        migrations.AddField(
            model_name="order",
            name="last_update_from_version",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
