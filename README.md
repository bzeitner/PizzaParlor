# Pizza-Driven Development

A deliberately small order builder and restaurant order service. The builder is static HTML/JavaScript served as one process; the Django JSON service runs separately and persists orders in SQLite. The service is the only pricing authority, so the preview shown while building and the amount stored at submission go through the same calculator, and the service refuses to charge a total the customer was not shown.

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

Open <http://localhost:8001>. If the service runs elsewhere, open `http://localhost:8001/?api=http://host:port/api` and set `BUILDER_ORIGINS` (comma-separated) for the service so the browser may call it.

To run all tests:

```bash
python manage.py test
```

The browser preview regression test uses Node.js' built-in test runner (no npm dependencies):

```bash
node --test builder/tests/preview.test.js
```

To play the kitchen, advance an order one step:

```bash
python manage.py advance_order ORDER_ID
```

## API

All bodies and responses are JSON. Validation failures return `400`, missing orders `404`, and conflicts `409` with a customer-readable `error.message` and a machine-readable `error.code`. A `409` about an existing order also includes that order, as it is now, under `order`.

### Menu

`GET /api/menu` returns sizes with base prices, topping categories with their percentage, toppings with their category, and the tax rate. The builder renders its form from this; it hard-codes no menu items.

### Preview a price

`POST /api/preview`

```json
{
  "items": [{"size": "large", "quantity": 2, "toppings": ["pepperoni", "bacon"]}],
  "promo_codes": ["ILOVEPIZZA"],
  "tip": {"mode": "percentage", "value": "20"}
}
```

Returns the written description, subtotal, discount, tax, tip and total as decimal strings, and `promo_notes`: reasons an entered code does not currently apply (for example SAVE5 on a $15 order).

### Submit an order

`POST /api/orders` accepts the same body plus an optional `expected_total`, the total the customer was shown, and requires `Idempotency-Key: <client-generated-uuid>`.

```bash
curl -X POST http://localhost:8000/api/orders \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: 3f6c2a4e-6c1b-4c1e-9d0a-2f1f4b7a9e11' \
  -d '{"items":[{"size":"medium","quantity":1,"toppings":["garlic"]}],"tip":{"mode":"dollars","value":"2"},"expected_total":"10.28"}'
```

- `201` with the order `id`, status label, version, normalized order, description and stored price.
- Retrying with the same key and body returns `200` with that same order.
- `409 idempotency_conflict`: the key was already used for different contents.
- `409 price_mismatch`: the service's total differs from `expected_total`. Nothing is stored; the response includes the service's `price`.

### Query, replace, or cancel

- `GET /api/orders` lists all orders, including cancelled ones, newest first.
- `GET /api/orders/{id}` returns the current order.
- `PUT /api/orders/{id}` fully replaces an order that is still `Not Started`. Body: `{"expected_version": 1, "order": { ...preview body... }, "expected_total": "12.34"}` (`expected_total` optional).
- `DELETE /api/orders/{id}` cancels an order that is still `Not Started`. Body: `{"expected_version": 1}`.

Refusals:

- `409 not_modifiable`: the kitchen has started (or finished) the order, or it is cancelled.
- `409 version_conflict`: the order changed since the version the client sent; refresh from the included `order` and try again.

Retries are safe. Cancelling an order that is already cancelled returns `200`. Re-sending the last successful update with the same starting version and contents returns `200` without changing anything again, unless the order has since been cancelled. Other stale updates return `409`.

### Restaurant status simulation

`POST /api/orders/{id}/advance` moves an order exactly one step through `Not Started → Started → Ready for Pickup → Delivered`. `expected_version` is optional. A cancelled or delivered order returns `409 state_conflict`. `python manage.py advance_order ORDER_ID` does the same from the command line.

```bash
curl -X POST http://localhost:8000/api/orders/ORDER_ID/advance
```

## Assumptions and decisions

- A topping charge is its category percentage of the selected pizza's base price, once per pizza. Duplicate toppings on one line are rejected.
- Money is calculated with `Decimal` and `ROUND_HALF_UP`. The item subtotal is rounded once after all line quantities, then discount, tax and tip are each rounded to cents. The total is exactly the sum of the displayed components, so the receipt always adds up.
- Tax is 6.5% of the discounted subtotal. Tips are not taxed.
- A percentage tip is applied to the discounted subtotal plus tax, the pre-tip bill, and is recalculated whenever the order changes. A dollar tip is added unchanged.
- Tips must be numbers with at most two decimal places; `2.005` is rejected rather than silently rounded. Percentages are 0–100 and dollar tips 0–10,000.
- `SAVE5` eligibility uses the subtotal before promo, and "over $20" is strict: exactly $20 does not qualify.
- An order carries a list of promo codes. Codes are trimmed, case-insensitive and de-duplicated. An unknown code is an error. `SAVE5` and `ILOVEPIZZA` together are rejected with a message rather than silently picking the better one.
- A code whose condition is not met (SAVE5 at $20 or less) stays on the order, is not applied, and the preview says why. If the customer adds pizzas it starts applying.
- Discounts from several compatible codes add up, each computed on the same pre-promo subtotal, and the total discount is capped at the subtotal.
- An order needs at least one line. Quantities are integers from 1 through 50.
- `PUT` is a full replacement rather than a partial update. The service validates and prices the entire replacement atomically.
- Cancellation adds a terminal `Cancelled` status. The brief lists four kitchen statuses but does not say how a customer observes a cancellation; making it a visible terminal state resolves that gap.
- The kitchen is the authority on its own steps, so it does not need a version to advance an order. Its update is still conditional on the status it read.
- Topping order in the description follows customer selection order. Line order follows the submitted order.
- No client-supplied price is ever used. The client may send the total it displayed only so the service can refuse to charge a different one.

## Design

### Money and the source of truth

`orders/pricing.py` is a pure pricing module. Inputs are normalized and validated against a menu, all percentage work uses `Decimal`, and explicit half-up rounding produces cents. Django calls it from `/preview`, order creation and order update. The browser never implements price rules: each change triggers a debounced preview request.

That design has one weak spot: what the customer sees could lag behind what they typed. Two things close it. The builder numbers its previews and ignores any response that is not the newest, and disables Send/Update until the displayed total belongs to the current form. It then sends that total as `expected_total`, and the service rejects the request with `409 price_mismatch` if its own calculation differs. A customer is never charged an amount that was not on their screen.

The persisted `Order` owns the charged component snapshots as integer cents, while `LineItem` keeps size, quantity and topping selections distinct. Historical responses stay stable if the menu changes later.

### Extensibility

The menu is data: `orders/menu.py` defines a `Menu` value with sizes, topping categories, toppings, tax rate and promos, and `normalize()` and `calculate()` take the menu as a parameter. Adding a size, topping or topping category is a data edit; the calculator looks up a base price and sums category rates without knowing any names. The builder reads the menu from `/api/menu`, so it needs no change either.

Promos are strategy objects (`orders/promos.py`) with three parts: `ineligible_reason(subtotal)` for the promo's own condition, `discount(subtotal)` for its amount, and `excludes` for the codes it cannot be combined with. The conflict check runs in both directions, so `SAVE5` declares `excludes={"ILOVEPIZZA"}` once. A new promo built from an existing kind (`PercentOff`, `AmountOffOver`) is one line in the menu. A new kind is a new subclass. Either way the pricing pipeline is unchanged, and `test_invariants.py` proves it by pricing a new size, category, topping and two promos with the unmodified calculator.

### Lifecycle, retries and races

**Submitting after a timeout.** Submission requires an idempotency key and stores a canonical hash of the normalized request. If a mobile client times out after the commit, it resends the same key and body and receives the original order instead of creating a second one. A key reused with different content is rejected, because silently returning the first order would hide a client bug. Two simultaneous retries are resolved by the unique constraint on the key; a test races four.

**Updating or cancelling after a timeout.** Every customer change supplies `expected_version`. If a cancel succeeded but the response was lost, the retry finds the order already cancelled and gets `200`. When an update succeeds, its starting version and content hash are stored together. A retry of that last update must match both values and the order must not be cancelled. This permits a genuine retry after the kitchen starts, but rejects a stale request whose contents merely match a later order. Other conflicts return `409` with the current order.

**Cancelling as the kitchen starts.** Start, update and cancel are each a conditional SQL update whose predicate includes the status (and version, for customer changes). SQLite serializes writers, so only one matching update can affect the row. If start wins, cancel gets `409 not_modifiable` with the order showing `Started`. If cancel wins, start gets `409`. A threaded test races the two 30 times on a file-backed database and checks that exactly one wins each time and the stored state matches. An order replacement performs the guard, price snapshot and line replacement in one `transaction.atomic()` block, so it cannot leave partial content. SQLite has no effective `SELECT FOR UPDATE`; compare-and-set avoids pretending it does.

### Deliberate cuts and next steps

Within the timebox I used a plain static UI, no API framework, no auth, and an unprotected restaurant endpoint. I did not add Docker, generated OpenAPI, browser automation, menu administration, payments or automatic kitchen timing. The menu is a Python data module rather than database records, and idempotency keys never expire.

Next I would:

- **Make `expected_total` required** on submit and update. It is optional today so the API stays easy to call by hand; the builder always sends it, but another client that leaves it out skips the check that the charged total is the one shown.
- **Limit order size:** a maximum number of line items per order and of toppings per pizza. Today only quantity (1–50) is limited, so a client could send an arbitrarily long list.
- Move the menu into versioned database records, protect restaurant operations, expire old idempotency keys, add request logging, and use PostgreSQL in production.

## Tests and selected invariants

The suite targets what would charge a customer wrongly or lose an order:

- **Exact prices:** every topping at every size against hand-worked values; a full worked example; half-cent cases where half-up and banker's rounding differ, for both discount and tax.
- **The receipt adds up:** for 500 seeded random orders, every amount is whole cents, the discount never exceeds the subtotal, the components sum to the total, and the total matches an independent exact-fraction calculation.
- **Promo rules:** strict SAVE5 boundary, the ineligibility note, conflicts rejected in either order, normalization of codes.
- **Extensibility:** new menu items and promos priced by the unchanged calculator.
- **One price:** preview equals submission; a submission or update with a different `expected_total` is refused and stores nothing.
- **Retries:** one order per idempotency key, including concurrent retries; retried cancel and update succeed; a key reused with different content is refused.
- **Lifecycle:** started orders cannot be changed, cancelled orders cannot be advanced, every kitchen step in order, and the cancel/start race with real threads.
- **Input handling:** invalid tips get specific messages, including falsey values supplied as the tip object, and non-object bodies get `400` rather than a crash.
- **Migration:** legacy single-promo orders preserve their code and stored price on upgrade. Databases that had already applied the original destructive migration cannot recover discarded codes without a backup.
- **Browser preview:** a delayed response arriving during the debounce after a form edit cannot re-enable submission.

Not covered: full browser automation (I checked the builder by hand: menu loading, promo notes, submit, double cancel), CORS, every invalid field permutation, multi-process contention (the race test uses threads in one process), large or abusive input, and accessibility.

## Commit history

Built locally without git; the history was split into logical commits afterwards. The fixes after the review were committed as they were made, mostly one per fix; the final commit bundles four smaller fixes.

## AI usage

I used ChatGPT/Codex to extract ambiguities from the exercise, draft implementation pieces and suggest lifecycle tests, and Claude Code to review the result and implement the review fixes (idempotent cancel and update retries, `expected_total`, the menu endpoint, promo conflicts, and the invariant tests). I rejected an initial row-locking approach using Django `select_for_update()` after checking current Django documentation: it has no locking effect on SQLite, so the implementation uses atomic conditional updates with versions instead. I manually verified the pricing order and cent results for a large two-pizza example (`$28.56` subtotal, `$2.86` discount, `$1.67` tax, `$5.47` tip, `$32.84` total) and encoded those values as an exact test rather than trusting generated arithmetic. The first version of the concurrency test let the kitchen win every race, so it never exercised the cancel path; I alternated which thread starts first and confirmed both outcomes occur.

Claude Code's first idempotent-update implementation acknowledged any request whose contents matched the current order. I found two cases where that was wrong: a stale request after the kitchen started, and A→B→A edits. I fixed it by storing the version each update started from, with tests for both. I also replaced its destructive promo-code migration with one that copies existing codes, plus a migration test.
