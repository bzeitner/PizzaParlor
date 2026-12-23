from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
TAX_RATE = Decimal("0.065")
SIZES = {"small": Decimal("5.00"), "medium": Decimal("7.00"), "large": Decimal("12.00")}
TOPPING_CATEGORIES = {"basic": Decimal("0.08"), "premium": Decimal("0.11")}
TOPPINGS = {
    "pepperoni": "basic", "sausage": "basic", "extra cheese": "basic",
    "onions": "basic", "black olives": "basic", "green peppers": "basic",
    "bacon": "premium", "chicken": "premium", "garlic": "premium",
    "artichoke hearts": "premium", "sun-dried tomatoes": "premium", "pineapple": "premium",
}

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

    def as_dict(self):
        return {name: f"{getattr(self, name):.2f}" for name in ("subtotal", "discount", "tax", "tip", "total")}

class Promo:
    code = ""
    def discount(self, subtotal):
        raise NotImplementedError

class LovePizzaPromo(Promo):
    code = "ILOVEPIZZA"
    def discount(self, subtotal):
        return money(subtotal * Decimal("0.10"))

class SaveFivePromo(Promo):
    code = "SAVE5"
    def discount(self, subtotal):
        return Decimal("5.00") if subtotal > Decimal("20.00") else Decimal("0.00")

PROMOS = {promo.code: promo for promo in (LovePizzaPromo(), SaveFivePromo())}

def normalize(payload):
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
        if size not in SIZES:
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
            if name not in TOPPINGS:
                raise PricingError(f"Pizza {index} has an invalid topping: {topping}.")
            if name in selected:
                raise PricingError(f"Pizza {index} contains duplicate topping: {name}.")
            selected.append(name)
        items.append({"size": size, "quantity": quantity, "toppings": selected})

    code = str(payload.get("promo_code") or "").strip().upper()
    if code and code not in PROMOS:
        raise PricingError("Promo code is not valid.")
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
    return {"items": items, "promo_code": code, "tip": {"mode": mode, "value": money(tip_value)}}

def calculate(normalized):
    subtotal = Decimal("0.00")
    for item in normalized["items"]:
        base = SIZES[item["size"]]
        unit = base + sum((base * TOPPING_CATEGORIES[TOPPINGS[name]] for name in item["toppings"]), Decimal("0.00"))
        subtotal += unit * item["quantity"]
    subtotal = money(subtotal)
    promo = PROMOS.get(normalized["promo_code"])
    discount = promo.discount(subtotal) if promo else Decimal("0.00")
    discounted = subtotal - discount
    tax = money(discounted * TAX_RATE)
    tip_data = normalized["tip"]
    if tip_data["mode"] == "percentage":
        tip = money((discounted + tax) * tip_data["value"] / Decimal("100"))
    else:
        tip = money(tip_data["value"])
    return PriceResult(subtotal, discount, tax, tip, money(discounted + tax + tip))

def describe(normalized):
    parts = []
    for item in normalized["items"]:
        toppings = ", ".join(item["toppings"]) if item["toppings"] else "no toppings"
        noun = "pizza" if item["quantity"] == 1 else "pizzas"
        parts.append(f'{item["quantity"]} {item["size"]} {noun} with {toppings}')
    return "; ".join(parts) + "."
