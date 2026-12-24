from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class PromoMigrationTests(TransactionTestCase):
    def test_legacy_promo_code_and_price_survive_schema_upgrade(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        original = [("orders", "0001_initial")]
        executor.migrate(original)

        LegacyOrder = executor.loader.project_state(original).apps.get_model("orders", "Order")
        discounted = LegacyOrder.objects.create(
            idempotency_key="legacy-promo", request_hash="a" * 64,
            promo_code="ILOVEPIZZA", subtotal_cents=1000, discount_cents=100,
            tax_cents=59, tip_cents=0, total_cents=959,
        )
        undiscounted = LegacyOrder.objects.create(
            idempotency_key="legacy-no-promo", request_hash="b" * 64,
            subtotal_cents=1000, discount_cents=0, tax_cents=65,
            tip_cents=0, total_cents=1065,
        )

        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        Order = executor.loader.project_state(latest).apps.get_model("orders", "Order")
        upgraded = Order.objects.get(pk=discounted.pk)
        self.assertEqual(upgraded.promo_codes, ["ILOVEPIZZA"])
        self.assertEqual(upgraded.discount_cents, 100)
        self.assertEqual(upgraded.total_cents, 959)
        self.assertEqual(Order.objects.get(pk=undiscounted.pk).promo_codes, [])
