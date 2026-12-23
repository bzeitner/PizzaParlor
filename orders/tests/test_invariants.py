"""Pricing invariants that hold for any order, not just the examples."""
import random
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from django.test import SimpleTestCase

from orders.menu import DEFAULT_MENU
from orders.pricing import ValidationError, calculate, normalize
from orders.promos import AmountOffOver, Promo


def price(items, codes=(), tip=None, menu=DEFAULT_MENU):
    payload = {"items": items, "promo_codes": list(codes)}
    if tip:
        payload["tip"] = tip
    return calculate(normalize(payload, menu), menu)


def half_up(value):
    """Independent oracle: round an exact Fraction of dollars to whole cents, half up."""
    cents = value * 100
    return Fraction(int(cents + Fraction(1, 2)) if cents >= 0 else -int(-cents + Fraction(1, 2)), 100)


class HandCheckedPrices(SimpleTestCase):
    # One pizza with one topping, worked out by hand: base + base x category rate.
    EXPECTED = {
        ("small", "basic"): "5.40", ("small", "premium"): "5.55",
        ("medium", "basic"): "7.56", ("medium", "premium"): "7.77",
        ("large", "basic"): "12.96", ("large", "premium"): "13.32",
    }

    def test_every_topping_at_every_size(self):
        for topping, category in DEFAULT_MENU.toppings.items():
            for size in DEFAULT_MENU.sizes:
                with self.subTest(size=size, topping=topping):
                    result = price([{"size": size, "quantity": 1, "toppings": [topping]}])
                    self.assertEqual(result.subtotal, Decimal(self.EXPECTED[size, category]))

    def test_discount_rounds_half_up_not_to_even(self):
        # 3 x (5.00 + 0.55) = 16.65; 10% = 1.665 -> 1.67 (banker's rounding would give 1.66).
        result = price([{"size": "small", "quantity": 3, "toppings": ["bacon"]}], ["ILOVEPIZZA"])
        self.assertEqual((result.subtotal, result.discount, result.tax, result.total),
                         (Decimal("16.65"), Decimal("1.67"), Decimal("0.97"), Decimal("15.95")))

    def test_tax_rounds_half_up_not_to_even(self):
        # 6.5% of 5.00 = 0.325 -> 0.33 (banker's rounding would give 0.32).
        self.assertEqual(price([{"size": "small", "quantity": 1}]).tax, Decimal("0.33"))


class ReceiptAddsUp(SimpleTestCase):
    def random_order(self, rng):
        items = [{
            "size": rng.choice(list(DEFAULT_MENU.sizes)),
            "quantity": rng.randint(1, 50),
            "toppings": rng.sample(list(DEFAULT_MENU.toppings), rng.randint(0, 5)),
        } for _ in range(rng.randint(1, 4))]
        codes = rng.choice([[], ["ILOVEPIZZA"], ["SAVE5"]])
        tip = rng.choice([None, {"mode": "dollars", "value": f"{rng.randint(0, 2000) / 100:.2f}"},
                          {"mode": "percentage", "value": str(rng.choice([0, 10, 15, 18, 20, 22.5]))}])
        return items, codes, tip

    def test_total_equals_the_displayed_components_for_random_orders(self):
        rng = random.Random(20261223)
        for _ in range(500):
            items, codes, tip = self.random_order(rng)
            with self.subTest(items=items, codes=codes, tip=tip):
                result = price(items, codes, tip)
                for amount in (result.subtotal, result.discount, result.tax, result.tip, result.total):
                    self.assertEqual(amount, amount.quantize(Decimal("0.01")), "every amount is whole cents")
                self.assertGreaterEqual(result.subtotal, result.discount)
                self.assertEqual(result.total, result.subtotal - result.discount + result.tax + result.tip)
                self.assertEqual(Fraction(result.total), self.oracle_total(items, codes, tip))

    def oracle_total(self, items, codes, tip):
        """Recompute the total with exact fractions, without using the pricing module."""
        rates = {"basic": Fraction(8, 100), "premium": Fraction(11, 100)}
        subtotal = Fraction(0)
        for item in items:
            base = Fraction(DEFAULT_MENU.sizes[item["size"]])
            subtotal += item["quantity"] * (base + sum(base * rates[DEFAULT_MENU.toppings[t]] for t in item["toppings"]))
        subtotal = half_up(subtotal)
        discount = Fraction(0)
        if "ILOVEPIZZA" in codes:
            discount = half_up(subtotal / 10)
        if "SAVE5" in codes and subtotal > 20:
            discount = Fraction(5)
        tax = half_up((subtotal - discount) * Fraction(65, 1000))
        bill = subtotal - discount + tax
        if tip is None:
            tip_amount = Fraction(0)
        elif tip["mode"] == "dollars":
            tip_amount = Fraction(tip["value"])
        else:
            tip_amount = half_up(bill * Fraction(tip["value"]) / 100)
        return bill + tip_amount


class NewMenuItemsNeedNoPricingChanges(SimpleTestCase):
    """Extending the menu is data plus, at most, a new Promo subclass; calculate() is untouched."""

    class BigSpender(Promo):
        code = "BIG15"
        excludes = frozenset({"SAVE5"})

        def ineligible_reason(self, subtotal):
            return None if subtotal >= 100 else "BIG15 needs a subtotal of $100.00 or more."

        def discount(self, subtotal):
            return (subtotal * Decimal("0.15")).quantize(Decimal("0.01"))

    def setUp(self):
        self.menu = replace(
            DEFAULT_MENU,
            sizes={**DEFAULT_MENU.sizes, "xl": Decimal("15.00")},
            topping_categories={**DEFAULT_MENU.topping_categories, "luxury": Decimal("0.15")},
            toppings={**DEFAULT_MENU.toppings, "truffle": "luxury"},
            promos={**DEFAULT_MENU.promos, "BIG10": AmountOffOver("BIG10", "10.00", "50.00", excludes={"ILOVEPIZZA"}),
                    "BIG15": self.BigSpender()},
        )

    def test_new_size_category_topping_and_promo_are_priced(self):
        # 3 x (15.00 + 15% of 15.00) = 51.75; BIG10 applies (over 50); tax 6.5% of 41.75 = 2.71375 -> 2.71.
        result = price([{"size": "xl", "quantity": 3, "toppings": ["truffle"]}], ["BIG10"], menu=self.menu)
        self.assertEqual((result.subtotal, result.discount, result.tax, result.total),
                         (Decimal("51.75"), Decimal("10.00"), Decimal("2.71"), Decimal("44.46")))

    def test_new_promo_with_its_own_condition_and_conflict(self):
        small = price([{"size": "xl", "quantity": 1}], ["BIG15"], menu=self.menu)
        self.assertEqual(small.promo_notes, ("BIG15 needs a subtotal of $100.00 or more.",))
        with self.assertRaisesRegex(ValidationError, "cannot be combined"):
            normalize({"items": [{"size": "xl", "quantity": 7}], "promo_codes": ["SAVE5", "BIG15"]}, self.menu)
        with self.assertRaisesRegex(ValidationError, "cannot be combined"):
            normalize({"items": [{"size": "xl", "quantity": 7}], "promo_codes": ["BIG10", "ILOVEPIZZA"]}, self.menu)

    def test_default_menu_is_unchanged(self):
        with self.assertRaisesRegex(ValidationError, "invalid size"):
            normalize({"items": [{"size": "xl", "quantity": 1}]})
