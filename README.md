# Pizza-Driven Development

A deliberately small order builder and restaurant order service. The builder is static HTML/JavaScript served as one process; the Django JSON service runs separately and persists orders in SQLite. The service is the only pricing authority, so the preview shown while building and the amount stored at submission go through the same calculator.

## Run locally

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8000
```

In a second terminal, serve the order builder:

```bash
python -m http.server 8001 --directory builder
```

Open <http://localhost:8001>. To run all tests:

```bash
python manage.py test
```

## API

All bodies and responses are JSON. Validation failures return `400`, missing orders `404`, and idempotency or lifecycle conflicts `409` with a customer-readable `error.message`.

### Preview a price

`POST /api/preview`

```json
{
  "items": [{"size": "large", "quantity": 2, "toppings": ["pepperoni", "bacon"]}],
  "promo_code": "ILOVEPIZZA",
  "tip": {"mode": "percentage", "value": "20"}
}
```

Returns the written description and subtotal, discount, tax, tip, and total as decimal strings.

### Submit an order

`POST /api/orders` accepts the same body and requires `Idempotency-Key: <client-generated-uuid>`. The response includes the order `id`, exact status label, version, description, normalized order, and stored price. Retrying an identical request with the same key returns that order. Reusing the key with different content returns `409`.

### Query, replace, or cancel

- `GET /api/orders` lists all orders, including cancelled orders, newest first. Each entry includes its ID, current status, version, line items with quantities, sizes and toppings, written description, and price breakdown.
- `GET /api/orders/{id}` queries the current order.
- `PUT /api/orders/{id}` fully replaces an order that is still `Not Started`. Body: `{"expected_version": 1, "order": { ...preview body... }}`.
- `DELETE /api/orders/{id}` cancels an order that is still `Not Started`. Body: `{"expected_version": 1}`.

The version is an optimistic concurrency token from the most recent response. A stale version returns `409`, prompting the client to refresh rather than overwrite a concurrent change.

To list orders from the command line:

```bash
curl http://localhost:8000/api/orders
```

Example response:

```json
{
  "orders": [
    {
      "id": "7c694659-ec47-4e74-ac94-c5d09f455881",
      "status": "Not Started",
      "version": 1,
      "order": {
        "items": [{"size": "medium", "quantity": 1, "toppings": ["garlic"]}],
        "promo_code": "",
        "tip": {"mode": "dollars", "value": "2.00"}
      },
      "description": "1 medium pizza with garlic.",
      "price": {"subtotal": "7.77", "discount": "0.00", "tax": "0.51", "tip": "2.00", "total": "10.28"}
    }
  ]
}
```

### Restaurant status simulation

The kitchen advances orders manually using `POST /api/orders/{id}/advance`. Each successful request advances the order by one status and increments its version. The table shows a newly submitted order that has not been edited.

| Status | Example version |
| --- | ---: |
| Not Started | 1 |
| Started | 2 |
| Ready for Pickup | 3 |
| Delivered | 4 |

First, retrieve the orders to see what needs to be prepared and obtain the order ID and current version.

```bash
curl -s http://localhost:8000/api/orders | python3 -m json.tool
```

For a new order at version 1, the kitchen starts preparation using the following command. Replace `ORDER_ID` with the actual ID.

```bash
curl -X POST http://localhost:8000/api/orders/ORDER_ID/advance \
  -H 'Content-Type: application/json' \
  -d '{"expected_version": 1}'
```

When preparation is complete, repeat the command using the returned version (2 in this example) to advance to `Ready for Pickup`. Repeat it again with the new version (3) to mark the order `Delivered`.

Always use the current version from the latest response or order list because customer edits also increment the version. A stale version returns `409 Conflict`. Delivered and cancelled orders cannot advance. The customer can refresh the status in the order builder after each kitchen action.

The endpoint simulates kitchen operations. Status progression is manual through the API.

## Assumptions and decisions

- A topping charge is its category percentage of the selected pizza's base price, once per pizza. Duplicate toppings on one line are rejected.
- Money is calculated with `Decimal` and `ROUND_HALF_UP`. The item subtotal is rounded once after all line quantities, then discount, tax, and tip are each rounded to cents. Display and persisted charge snapshots are whole cents.
- Tax is 6.5% of the discounted subtotal. Tips are not taxed.
- A percentage tip is applied to the discounted subtotal plus tax—the pre-tip bill. A dollar tip is added unchanged.
- `SAVE5` eligibility uses the subtotal before promo, and “over $20” is strict: exactly $20 does not qualify.
- One promo field means one code per order, so `SAVE5` and `ILOVEPIZZA` cannot be combined by construction. Promo input is trimmed and case-insensitive.
- An order needs at least one line. Quantities are integers from 1 through 50. Tip percentages are 0–100 and dollar tips 0–10,000. These upper limits prevent obvious accidental input.
- `PUT` is a full replacement rather than a partial update. The service validates and prices the entire replacement atomically.
- Cancellation adds a terminal `Cancelled` status. The brief lists four kitchen statuses but does not say how a customer observes a cancellation; making it a visible terminal state resolves that gap.
- Topping order in the description follows customer selection order. Line order follows the submitted order.
- No client-supplied price is accepted. A submitted order is recalculated, then its exact price components are stored as an audit snapshot.

## Design

### Money and the source of truth

`orders/pricing.py` is a pure pricing module. Inputs are normalized and validated, all percentage work uses `Decimal`, and explicit half-up rounding produces cents. Django calls this module from both `/preview` and order creation/update. The browser never implements price rules: each change triggers a debounced preview request. That adds a network dependency to the running total but guarantees there is one executable source of truth and the restaurant never trusts a client total.

The persisted `Order` owns the charged component snapshots as integer cents, while `LineItem` keeps size, quantity, and topping selections distinct. This makes historical responses stable if menu configuration changes later.

### Extensibility

Sizes, topping categories, and toppings are registries. The calculator looks up a base price, then sums category rates; adding registry data does not change its algorithm. Promo behavior uses small strategy objects in a `PROMOS` registry. A new conditional promo adds a class implementing `discount`; a production follow-up would extend the interface with `eligible()` and a `conflicts` set, then accept a list of promo codes. With the current single-code requirement, mutual exclusion is enforced structurally.

### Lifecycle, retries, and races

Submission requires a unique idempotency key and stores a canonical request hash. If a mobile client times out after commit, it resends the same key and body and receives the original ID instead of creating a second pizza order. A key reused with different content is rejected because silently returning the first order would hide a client bug.

Every mutation supplies `expected_version`. Start, update, and cancel use a conditional SQL update whose predicate includes status and version. SQLite serializes writers, so if start races cancel, only one matching update can affect the row. If start wins, cancel gets `409`; if cancel wins, start gets `409`. An order replacement performs the guard, price snapshot, and child-line replacement in one `transaction.atomic()` block, so it cannot leave partial content. SQLite does not provide effective `SELECT FOR UPDATE`; conditional compare-and-set avoids pretending it does. The database uses `IMMEDIATE` transactions and keeps them short.

### Deliberate cuts and next steps

Within the timebox I used a plain static UI, a local-only CORS origin, no API framework, no auth, and a restaurant-only endpoint without protection. I did not add Docker, generated OpenAPI, browser automation, menu administration, payments, or automatic kitchen timing. Next I would move menu registries into versioned database records, protect restaurant operations, add request logging/observability, run real parallel-process race tests, make repeat cancellation idempotent, and use PostgreSQL in production.

## Tests and selected invariants

The suite targets high-risk invariants: exact Decimal arithmetic and rounding across both topping categories, discount-before-tax, the strict `SAVE5` boundary, percentage tip basis, duplicate topping validation, preview/submission equality, one-order idempotent retry, conflicting key rejection, lifecycle guards, and the single-winner version rule. These matter more than route-only happy-path tests because pricing or duplicate/racy submission errors charge real customers incorrectly.

Not covered in the timebox: browser rendering, CORS behavior, every invalid field permutation, true simultaneous multi-process SQLite contention, every legal status step, very large input/load behavior, and accessibility testing.

## AI usage

I used ChatGPT/Codex to extract ambiguities from the exercise, draft implementation pieces, and suggest lifecycle tests. I rejected an initial row-locking approach using Django `select_for_update()` after checking current Django documentation: it has no locking effect on SQLite, so the implementation uses atomic conditional updates with versions instead. I manually verified the pricing order and cent results for a large two-pizza example (`$28.56` subtotal, `$2.86` discount, `$1.67` tax, `$5.47` tip, `$32.84` total) and encoded those values as an exact test rather than trusting generated arithmetic.
