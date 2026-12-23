import json
import uuid
from django.test import TestCase
from orders.models import Order, OrderStatus

ORDER = {"items": [{"size": "medium", "quantity": 1, "toppings": ["garlic"]}], "tip": {"mode": "dollars", "value": "2"}}

class OrderApiTests(TestCase):
    def post_order(self, key, payload=ORDER):
        return self.client.post("/api/orders", data=json.dumps(payload), content_type="application/json", headers={"Idempotency-Key": key})

    def test_list_orders_returns_empty_collection(self):
        response = self.client.get("/api/orders")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"orders": []})

    def test_list_orders_returns_current_statuses_and_full_order_contents(self):
        started = self.post_order(str(uuid.uuid4())).json()
        cancelled = self.post_order(str(uuid.uuid4())).json()
        pending = self.post_order(str(uuid.uuid4()), {
            "items": [
                {"size": "large", "quantity": 2, "toppings": ["pepperoni", "bacon"]},
                {"size": "small", "quantity": 1, "toppings": []},
            ],
        }).json()
        started = self.client.post(
            f'/api/orders/{started["id"]}/advance',
            data=json.dumps({"expected_version": started["version"]}),
            content_type="application/json",
        ).json()
        cancelled = self.client.delete(
            f'/api/orders/{cancelled["id"]}',
            data=json.dumps({"expected_version": cancelled["version"]}),
            content_type="application/json",
        ).json()
        response = self.client.get("/api/orders")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["orders"], [pending, cancelled, started])
        self.assertEqual(pending["description"], "2 large pizzas with pepperoni, bacon; 1 small pizza with no toppings.")
        self.assertEqual(cancelled["status"], "Cancelled")
        self.assertEqual(started["status"], "Started")

    def test_preview_and_submission_have_identical_price(self):
        preview = self.client.post("/api/preview", data=json.dumps(ORDER), content_type="application/json").json()
        submitted = self.post_order(str(uuid.uuid4())).json()
        self.assertEqual(preview["price"], submitted["price"])

    def test_submission_retry_returns_same_order(self):
        key = str(uuid.uuid4())
        first, second = self.post_order(key), self.post_order(key)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(Order.objects.count(), 1)

    def test_submission_key_remains_retryable_after_order_update(self):
        key = str(uuid.uuid4())
        created = self.post_order(key).json()
        replacement = {"items": [{"size": "large", "quantity": 1}]}
        updated = self.client.put(
            f'/api/orders/{created["id"]}',
            data=json.dumps({"expected_version": created["version"], "order": replacement}),
            content_type="application/json",
        )
        retried = self.post_order(key)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["id"], created["id"])

    def test_idempotency_key_rejects_different_payload(self):
        key = str(uuid.uuid4()); self.post_order(key)
        response = self.post_order(key, {"items": [{"size": "large", "quantity": 1}]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "idempotency_conflict")

    def test_started_order_cannot_be_updated_or_cancelled(self):
        created = self.post_order(str(uuid.uuid4())).json()
        advanced = self.client.post(f'/api/orders/{created["id"]}/advance', data=json.dumps({"expected_version": created["version"]}), content_type="application/json").json()
        self.assertEqual(advanced["status"], "Started")
        update = self.client.put(f'/api/orders/{created["id"]}', data=json.dumps({"expected_version": advanced["version"], "order": ORDER}), content_type="application/json")
        cancel = self.client.delete(f'/api/orders/{created["id"]}', data=json.dumps({"expected_version": advanced["version"]}), content_type="application/json")
        self.assertEqual((update.status_code, cancel.status_code), (409, 409))

    def test_stale_version_loses_lifecycle_race(self):
        created = self.post_order(str(uuid.uuid4())).json()
        cancel = self.client.delete(f'/api/orders/{created["id"]}', data=json.dumps({"expected_version": created["version"]}), content_type="application/json")
        advance = self.client.post(f'/api/orders/{created["id"]}/advance', data=json.dumps({"expected_version": created["version"]}), content_type="application/json")
        self.assertEqual((cancel.status_code, advance.status_code), (200, 409))
        self.assertEqual(cancel.json()["status"], OrderStatus.CANCELLED.label)

    def test_non_object_bodies_are_rejected_with_400(self):
        created = self.post_order(str(uuid.uuid4())).json()
        for method, url in (("put", f'/api/orders/{created["id"]}'), ("delete", f'/api/orders/{created["id"]}'),
                            ("post", f'/api/orders/{created["id"]}/advance'), ("post", "/api/preview")):
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url, data="[]", content_type="application/json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("JSON object", response.json()["error"]["message"])

    def test_menu_endpoint_lists_every_size_and_topping(self):
        menu = self.client.get("/api/menu").json()
        self.assertEqual([s["id"] for s in menu["sizes"]], ["small", "medium", "large"])
        self.assertEqual(len(menu["toppings"]), 12)
        self.assertEqual(menu["tax_percent"], "6.5")
