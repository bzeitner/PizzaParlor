"""Real threads racing on a file-backed SQLite database."""
import json
import threading
import uuid

from django.db import connections
from django.test import Client, TransactionTestCase

from orders.models import Order, OrderStatus

ORDER = {"items": [{"size": "small", "quantity": 1}]}


class CancelRacesKitchenStart(TransactionTestCase):
    def race(self, *requests):
        barrier, results = threading.Barrier(len(requests)), {}

        def run(name, request):
            try:
                barrier.wait()
                results[name] = request(Client())
            finally:
                connections.close_all()

        threads = [threading.Thread(target=run, args=item) for item in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def test_exactly_one_of_cancel_and_start_wins(self):
        winners = set()
        for attempt in range(30):
            created = Client().post("/api/orders", data=json.dumps(ORDER), content_type="application/json",
                                    headers={"Idempotency-Key": str(uuid.uuid4())}).json()
            url = f'/api/orders/{created["id"]}'
            body = json.dumps({"expected_version": 1})
            contenders = [
                ("cancel", lambda c: c.delete(url, data=body, content_type="application/json").status_code),
                ("start", lambda c: c.post(f"{url}/advance", data=body, content_type="application/json").status_code),
            ]
            results = self.race(*(contenders if attempt % 2 else contenders[::-1]))
            self.assertEqual(sorted(results.values()), [200, 409], results)
            order = Order.objects.get(pk=created["id"])
            expected = OrderStatus.CANCELLED if results["cancel"] == 200 else OrderStatus.STARTED
            self.assertEqual((order.status, order.version), (expected, 2))
            winners.add(expected)
        # Not asserted: which side wins is up to the scheduler. Printed to show both paths ran.
        print(f"\nrace winners seen: {sorted(winners)}")

    def test_concurrent_retries_of_one_submission_create_one_order(self):
        key = str(uuid.uuid4())
        submit = lambda c: c.post("/api/orders", data=json.dumps(ORDER), content_type="application/json",
                                  headers={"Idempotency-Key": key}).json()["id"]
        results = self.race(*[(n, submit) for n in range(4)])
        self.assertEqual(len(set(results.values())), 1)
        self.assertEqual(Order.objects.count(), 1)
