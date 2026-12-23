from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .menu import DEFAULT_MENU

CENT = Decimal("0.01")

class PricingError(ValueError):
    pass

def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)

def cents(value):
    return int((money(value) * 100).to_integral_exact())

@dataclass(frozen=True)
class PriceResult:
    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    tip: Decimal
    total: Decimal
    promo_notes: tuple = ()

    def as_dict(self):
        return {name: f"{getattr(self, name):.2f}" for name in ("subtotal", "discount", "tax", "tip", "total")}

def normalize(payload, menu=DEFAULT_MENU):
    if not isinstance(payload, dict):
        raise PricingError("Order must be a JSON object.")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise PricingError("Add at least one pizza to the order.")
    items = []
    for index, raw in enumerate(raw_items, 1):
        if not isinstance(raw, dict):
            raise PricingError(f"Pizza {index} must be an object.")
        size = str(raw.get("size", "")).strip().lower()
        if size not in menu.sizes:
            raise PricingError(f"Pizza {index} has an invalid size.")
        quantity = raw.get("quantity")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 50:
            raise PricingError(f"Pizza {index} quantity must be a whole number from 1 to 50.")
        raw_toppings = raw.get("toppings", [])
        if not isinstance(raw_toppings, list):
            raise PricingError(f"Pizza {index} toppings must be a list.")
        selected = []
        for topping in raw_toppings:
            name = str(topping).strip().lower()
            if name not in menu.toppings:
                raise PricingError(f"Pizza {index} has an invalid topping: {topping}.")
            if name in selected:
                raise PricingError(f"Pizza {index} contains duplicate topping: {name}.")
            selected.append(name)
        items.append({"size": size, "quantity": quantity, "toppings": selected})

    codes = normalize_promo_codes(payload.get("promo_codes", []), menu)
    raw_tip = payload.get("tip") or {"mode": "dollars", "value": "0"}
    if not isinstance(raw_tip, dict):
        raise PricingError("Tip must include a mode and value.")
    mode = str(raw_tip.get("mode", "")).strip().lower()
    if mode not in {"dollars", "percentage"}:
        raise PricingError("Tip mode must be dollars or percentage.")
    try:
        tip_value = Decimal(str(raw_tip.get("value", "0")))
    except (InvalidOperation, ValueError):
        raise PricingError("Tip must be a valid number.") from None
    if not tip_value.is_finite():
        raise PricingError("Tip must be a valid number.")
    if tip_value < 0:
        raise PricingError("Tip cannot be negative.")
    if tip_value.as_tuple().exponent < -2:
        raise PricingError("Tip can have at most 2 decimal places.")
    if mode == "percentage" and tip_value > 100:
        raise PricingError("Tip percentage cannot exceed 100%.")
    if mode == "dollars" and tip_value > Decimal("10000"):
        raise PricingError("Dollar tip is too large.")
    return {"items": items, "promo_codes": codes, "tip": {"mode": mode, "value": money(tip_value)}}

def normalize_promo_codes(raw_codes, menu):
    if not isinstance(raw_codes, list) or not all(isinstance(code, str) for code in raw_codes):
        raise PricingError("Promo codes must be a list of codes.")
    codes = []
    for raw in raw_codes:
        code = raw.strip().upper()
        if not code or code in codes:
            continue
        if code not in menu.promos:
            raise PricingError(f"Promo code {raw.strip()} is not valid.")
        for other in codes:
            if other in menu.promos[code].excludes or code in menu.promos[other].excludes:
                raise PricingError(f"{code} cannot be combined with {other}.")
        codes.append(code)
    return codes

def calculate(normalized, menu=DEFAULT_MENU):
    subtotal = Decimal("0.00")
    for item in normalized["items"]:
        base = menu.sizes[item["size"]]
        unit = base + sum((base * menu.topping_categories[menu.toppings[name]] for name in item["toppings"]), Decimal("0.00"))
        subtotal += unit * item["quantity"]
    subtotal = money(subtotal)
    discount, notes = Decimal("0.00"), []
    for code in normalized["promo_codes"]:
        promo = menu.promos[code]
        reason = promo.ineligible_reason(subtotal)
        if reason:
            notes.append(reason)
        else:
            discount += promo.discount(subtotal)
    discount = min(discount, subtotal)
    discounted = subtotal - discount
    tax = money(discounted * menu.tax_rate)
    tip_data = normalized["tip"]
    if tip_data["mode"] == "percentage":
        tip = money((discounted + tax) * tip_data["value"] / Decimal("100"))
    else:
        tip = money(tip_data["value"])
    return PriceResult(subtotal, discount, tax, tip, money(discounted + tax + tip), tuple(notes))

def describe(normalized):
    parts = []
    for item in normalized["items"]:
        toppings = ", ".join(item["toppings"]) if item["toppings"] else "no toppings"
        noun = "pizza" if item["quantity"] == 1 else "pizzas"
        parts.append(f'{item["quantity"]} {item["size"]} {noun} with {toppings}')
    return "; ".join(parts) + "."
