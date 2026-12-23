import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .menu import DEFAULT_MENU
from .models import LineItem, Order, OrderStatus
from .pricing import PricingError, calculate, cents, describe, normalize

STATUS_NEXT = {
    OrderStatus.NOT_STARTED: OrderStatus.STARTED,
    OrderStatus.STARTED: OrderStatus.READY,
    OrderStatus.READY: OrderStatus.DELIVERED,
}

def error(message, status=400, code="invalid_request", **extra):
    return JsonResponse({"error": {"code": code, "message": message}, **extra}, status=status)

def lifecycle_conflict(order):
    """409 that says why the change was refused and includes the order as it is now."""
    if order.status != OrderStatus.NOT_STARTED:
        return error(f"The order is {order.get_status_display()} and can no longer be changed.", 409,
                     "not_modifiable", order=order_payload(order))
    return error("The order changed since you last loaded it. Review it and try again.", 409,
                 "version_conflict", order=order_payload(order))

def price_mismatch(data, price):
    """409 response if the client says it showed a different total, else None."""
    raw = data.get("expected_total")
    if raw is None:
        return None
    try:
        shown = Decimal(str(raw))
    except InvalidOperation:
        shown = None
    if shown is None or not shown.is_finite() or isinstance(raw, bool):
        raise PricingError('expected_total must be an amount such as "12.34".')
    if shown != price.total:
        return error(f"The total is now ${price.total:.2f}, not ${shown:.2f}. Review the order and send it again.",
                     409, "price_mismatch", price=price.as_dict())
    return None

def load(order_id):
    return Order.objects.prefetch_related("items").get(pk=order_id)

def body(request):
    try:
        data = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise PricingError("Request body must be valid JSON.") from None
    if not isinstance(data, dict):
        raise PricingError("Request body must be a JSON object.")
    return data

def canonical_hash(normalized):
    value = {**normalized, "tip": {**normalized["tip"], "value": str(normalized["tip"]["value"])}}
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()

def order_payload(order):
    normalized = {
        "items": [{"size": i.size, "quantity": i.quantity, "toppings": i.toppings} for i in order.items.all()],
        "promo_codes": order.promo_codes,
        "tip": {"mode": order.tip_mode, "value": order.tip_value},
    }
    return {
        "id": str(order.id), "status": order.get_status_display(), "version": order.version,
        "order": {**normalized, "tip": {**normalized["tip"], "value": f'{order.tip_value:.2f}'}},
        "description": describe(normalized),
        "price": {
            "subtotal": f"{Decimal(order.subtotal_cents) / 100:.2f}",
            "discount": f"{Decimal(order.discount_cents) / 100:.2f}",
            "tax": f"{Decimal(order.tax_cents) / 100:.2f}",
            "tip": f"{Decimal(order.tip_cents) / 100:.2f}",
            "total": f"{Decimal(order.total_cents) / 100:.2f}",
        },
    }

def assign_price(order, normalized, price):
    order.promo_codes = normalized["promo_codes"]
    order.tip_mode = normalized["tip"]["mode"]
    order.tip_value = normalized["tip"]["value"]
    order.subtotal_cents = cents(price.subtotal)
    order.discount_cents = cents(price.discount)
    order.tax_cents = cents(price.tax)
    order.tip_cents = cents(price.tip)
    order.total_cents = cents(price.total)

def replace_items(order, items):
    order.items.all().delete()
    LineItem.objects.bulk_create([LineItem(order=order, **item) for item in items])

@require_http_methods(["GET"])
def menu(request):
    return JsonResponse(DEFAULT_MENU.as_dict())

@require_http_methods(["POST"])
def preview(request):
    try:
        normalized = normalize(body(request))
        price = calculate(normalized)
        return JsonResponse({"price": price.as_dict(), "promo_notes": list(price.promo_notes), "description": describe(normalized)})
    except PricingError as exc:
        return error(str(exc))

@require_http_methods(["GET", "POST"])
def order_collection(request):
    if request.method == "GET":
        with transaction.atomic():
            orders = Order.objects.prefetch_related("items").order_by("-created_at", "id")
            return JsonResponse({"orders": [order_payload(order) for order in orders]})
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        return error("Idempotency-Key header is required and must be at most 128 characters.")
    try:
        data = body(request)
        normalized = normalize(data)
        digest = canonical_hash(normalized)
        existing = Order.objects.filter(idempotency_key=key).first()
        if existing:
            if existing.request_hash != digest:
                return error("That idempotency key was already used for a different order.", 409, "idempotency_conflict")
            return JsonResponse(order_payload(existing))
        price = calculate(normalized)
        mismatch = price_mismatch(data, price)
        if mismatch:
            return mismatch
        try:
            with transaction.atomic():
                order = Order(idempotency_key=key, request_hash=digest, content_hash=digest)
                assign_price(order, normalized, price)
                order.save()
                replace_items(order, normalized["items"])
        except IntegrityError:
            existing = Order.objects.get(idempotency_key=key)
            if existing.request_hash != digest:
                return error("That idempotency key was already used for a different order.", 409, "idempotency_conflict")
            return JsonResponse(order_payload(existing))
        return JsonResponse(order_payload(order), status=201)
    except PricingError as exc:
        return error(str(exc))

@require_http_methods(["GET", "PUT", "DELETE"])
def order_detail(request, order_id):
    try:
        order = Order.objects.prefetch_related("items").get(pk=order_id)
    except Order.DoesNotExist:
        return error("Order not found.", 404, "not_found")
    if request.method == "GET":
        return JsonResponse(order_payload(order))
    try:
        data = body(request)
        expected = data.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise PricingError("expected_version must be a whole number.")
        if request.method == "DELETE":
            changed = Order.objects.filter(pk=order.pk, status=OrderStatus.NOT_STARTED, version=expected).update(
                status=OrderStatus.CANCELLED, version=F("version") + 1
            )
            order = load(order.pk)
            # A retried cancel finds the order already cancelled: report success, not a conflict.
            if not changed and order.status != OrderStatus.CANCELLED:
                return lifecycle_conflict(order)
        else:
            normalized = normalize(data.get("order"))
            digest = canonical_hash(normalized)
            price = calculate(normalized)
            mismatch = price_mismatch(data, price)
            if mismatch:
                return mismatch
            with transaction.atomic():
                changed = Order.objects.filter(pk=order.pk, status=OrderStatus.NOT_STARTED, version=expected).update(version=F("version") + 1)
                if changed:
                    order.refresh_from_db()
                    assign_price(order, normalized, price)
                    order.content_hash = digest
                    order.save()
                    replace_items(order, normalized["items"])
            order = load(order.pk)
            # A retried update finds its own contents already applied after the version it
            # was based on: report success instead of a conflict.
            already_applied = (order.content_hash == digest and order.version > expected
                               and order.status != OrderStatus.CANCELLED)
            if not changed and not already_applied:
                return lifecycle_conflict(order)
        return JsonResponse(order_payload(order))
    except PricingError as exc:
        return error(str(exc))

@require_http_methods(["POST"])
def advance_order(request, order_id):
    try:
        data = body(request)
        expected = data.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise PricingError("expected_version must be a whole number.")
        order = Order.objects.get(pk=order_id)
        next_status = STATUS_NEXT.get(order.status)
        if not next_status:
            return error("Order cannot be advanced from its current status.", 409, "state_conflict")
        changed = Order.objects.filter(pk=order.pk, status=order.status, version=expected).update(status=next_status, version=F("version") + 1)
        if not changed:
            return error("Order changed before it could be advanced.", 409, "state_conflict")
        return JsonResponse(order_payload(Order.objects.prefetch_related("items").get(pk=order.pk)))
    except Order.DoesNotExist:
        return error("Order not found.", 404, "not_found")
    except PricingError as exc:
        return error(str(exc))

