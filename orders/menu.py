"""The restaurant's menu as data. Pricing code reads it; it never hard-codes items."""
from dataclasses import dataclass
from decimal import Decimal

from .promos import AmountOffOver, PercentOff


def _percent(rate):
    return format((rate * 100).normalize(), "f")


@dataclass(frozen=True)
class Menu:
    sizes: dict               # size id -> base price
    topping_categories: dict  # category id -> share of the base price
    toppings: dict            # topping id -> category id
    tax_rate: Decimal
    promos: dict              # code -> Promo

    def as_dict(self):
        return {
            "sizes": [{"id": size, "base_price": f"{price:.2f}"} for size, price in self.sizes.items()],
            "topping_categories": [{"id": cat, "percent_of_base": _percent(rate)} for cat, rate in self.topping_categories.items()],
            "toppings": [{"id": topping, "category": cat} for topping, cat in self.toppings.items()],
            "tax_percent": _percent(self.tax_rate),
        }


def _promos(*promos):
    return {promo.code: promo for promo in promos}


DEFAULT_MENU = Menu(
    sizes={"small": Decimal("5.00"), "medium": Decimal("7.00"), "large": Decimal("12.00")},
    topping_categories={"basic": Decimal("0.08"), "premium": Decimal("0.11")},
    toppings={
        "pepperoni": "basic", "sausage": "basic", "extra cheese": "basic",
        "onions": "basic", "black olives": "basic", "green peppers": "basic",
        "bacon": "premium", "chicken": "premium", "garlic": "premium",
        "artichoke hearts": "premium", "sun-dried tomatoes": "premium", "pineapple": "premium",
    },
    tax_rate=Decimal("0.065"),
    promos=_promos(
        PercentOff("ILOVEPIZZA", "0.10"),
        AmountOffOver("SAVE5", "5.00", threshold="20.00", excludes={"ILOVEPIZZA"}),
    ),
)
