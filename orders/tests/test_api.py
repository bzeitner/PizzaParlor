import json
import uuid
from io import StringIO
from django.core.management import CommandError, call_command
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
        for response in (update, cancel):
            self.assertEqual(response.json()["error"]["code"], "not_modifiable")
            self.assertEqual(response.json()["order"]["status"], "Started")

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

    def cancel(self, order_id, version):
        return self.client.delete(f"/api/orders/{order_id}", data=json.dumps({"expected_version": version}), content_type="application/json")

    def put(self, order_id, version, payload):
        return self.client.put(f"/api/orders/{order_id}", data=json.dumps({"expected_version": version, "order": payload}), content_type="application/json")

    def test_retried_cancel_after_timeout_succeeds(self):
        created = self.post_order(str(uuid.uuid4())).json()
        first, retry = self.cancel(created["id"], created["version"]), self.cancel(created["id"], created["version"])
        self.assertEqual((first.status_code, retry.status_code), (200, 200))
        self.assertEqual(retry.json(), first.json())
        self.assertEqual(retry.json()["status"], "Cancelled")

    def test_retried_update_after_timeout_succeeds_without_a_second_change(self):
        created = self.post_order(str(uuid.uuid4())).json()
        replacement = {"items": [{"size": "large", "quantity": 1}]}
        first, retry = self.put(created["id"], 1, replacement), self.put(created["id"], 1, replacement)
        self.assertEqual((first.status_code, retry.status_code), (200, 200))
        self.assertEqual(retry.json()["version"], 2)

    def test_matching_original_contents_are_not_an_update_retry_after_start(self):
        created = self.post_order(str(uuid.uuid4())).json()
        self.client.post(f'/api/orders/{created["id"]}/advance', content_type="application/json")
        response = self.put(created["id"], 1, ORDER)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "not_modifiable")

    def test_real_update_retry_succeeds_after_kitchen_starts(self):
        created = self.post_order(str(uuid.uuid4())).json()
        replacement = {"items": [{"size": "large", "quantity": 1}]}
        self.assertEqual(self.put(created["id"], 1, replacement).status_code, 200)
        self.client.post(f'/api/orders/{created["id"]}/advance', content_type="application/json")
        response = self.put(created["id"], 1, replacement)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "Started")
        self.assertEqual(response.json()["version"], 3)

    def test_matching_contents_from_later_update_do_not_acknowledge_stale_request(self):
        created = self.post_order(str(uuid.uuid4())).json()
        replacement = {"items": [{"size": "large", "quantity": 1}]}
        self.assertEqual(self.put(created["id"], 1, replacement).status_code, 200)
        self.assertEqual(self.put(created["id"], 2, ORDER).status_code, 200)
        response = self.put(created["id"], 1, ORDER)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "version_conflict")
        self.assertEqual(response.json()["order"]["version"], 3)

    def test_stale_update_with_different_contents_is_a_version_conflict(self):
        created = self.post_order(str(uuid.uuid4())).json()
        self.put(created["id"], 1, {"items": [{"size": "large", "quantity": 1}]})
        stale = self.put(created["id"], 1, {"items": [{"size": "small", "quantity": 3}]})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "version_conflict")
        self.assertEqual(stale.json()["order"]["version"], 2)

    def test_update_retry_does_not_revive_a_cancelled_order(self):
        created = self.post_order(str(uuid.uuid4())).json()
        self.cancel(created["id"], 1)
        response = self.put(created["id"], 1, ORDER)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "not_modifiable")

    def test_submission_rejects_a_total_the_customer_was_not_shown(self):
        response = self.post_order(str(uuid.uuid4()), {**ORDER, "expected_total": "10.27"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "price_mismatch")
        self.assertEqual(response.json()["price"]["total"], "10.28")
        self.assertEqual(Order.objects.count(), 0)

    def test_submission_and_update_accept_the_previewed_total(self):
        shown = self.client.post("/api/preview", data=json.dumps(ORDER), content_type="application/json").json()["price"]["total"]
        created = self.post_order(str(uuid.uuid4()), {**ORDER, "expected_total": shown})
        self.assertEqual(created.status_code, 201)
        replacement = {"items": [{"size": "large", "quantity": 1}]}
        stale = self.client.put(f'/api/orders/{created.json()["id"]}', content_type="application/json",
                                data=json.dumps({"expected_version": 1, "order": replacement, "expected_total": shown}))
        self.assertEqual(stale.json()["error"]["code"], "price_mismatch")
        self.assertEqual(Order.objects.get().total_cents, 1028)

    def test_malformed_expected_total_is_a_400(self):
        response = self.post_order(str(uuid.uuid4()), {**ORDER, "expected_total": "about ten"})
        self.assertEqual(response.status_code, 400)

    def test_kitchen_can_advance_without_a_version_through_every_step(self):
        created = self.post_order(str(uuid.uuid4())).json()
        statuses = [self.client.post(f'/api/orders/{created["id"]}/advance', content_type="application/json").json()["status"] for _ in range(3)]
        self.assertEqual(statuses, ["Started", "Ready for Pickup", "Delivered"])
        done = self.client.post(f'/api/orders/{created["id"]}/advance', content_type="application/json")
        self.assertEqual(done.status_code, 409)
        self.assertEqual(done.json()["order"]["status"], "Delivered")

    def test_cancelled_order_cannot_be_advanced(self):
        created = self.post_order(str(uuid.uuid4())).json()
        self.cancel(created["id"], 1)
        self.assertEqual(self.client.post(f'/api/orders/{created["id"]}/advance', content_type="application/json").status_code, 409)

    def test_advance_order_command(self):
        created = self.post_order(str(uuid.uuid4())).json()
        out = StringIO()
        call_command("advance_order", created["id"], stdout=out)
        self.assertIn("Started (version 2)", out.getvalue())
        with self.assertRaisesRegex(CommandError, "No order"):
            call_command("advance_order", str(uuid.uuid4()))
