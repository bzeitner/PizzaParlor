from decimal import Decimal
from django.test import SimpleTestCase
from orders.pricing import ValidationError, calculate, describe, normalize

class PricingTests(SimpleTestCase):
    def test_exact_price_with_toppings_promo_tax_and_percentage_tip(self):
        order = normalize({"items": [{"size": "large", "quantity": 2, "toppings": ["pepperoni", "bacon"]}], "promo_codes": ["ILOVEPIZZA"], "tip": {"mode": "percentage", "value": "20"}})
        price = calculate(order)
        self.assertEqual((price.subtotal, price.discount, price.tax, price.tip, price.total), (Decimal("28.56"), Decimal("2.86"), Decimal("1.67"), Decimal("5.47"), Decimal("32.84")))

    def test_save5_requires_strictly_over_twenty(self):
        at_threshold = normalize({"items": [{"size": "small", "quantity": 4}], "promo_codes": ["SAVE5"]})
        over_threshold = normalize({"items": [{"size": "small", "quantity": 5}], "promo_codes": ["SAVE5"]})
        self.assertEqual(calculate(at_threshold).discount, Decimal("0.00"))
        self.assertEqual(calculate(over_threshold).discount, Decimal("5.00"))

    def test_description_and_duplicate_topping_validation(self):
        order = normalize({"items": [{"size": "small", "quantity": 1, "toppings": []}]})
        self.assertEqual(describe(order), "1 small pizza with no toppings.")
        with self.assertRaisesRegex(ValidationError, "duplicate"):
            normalize({"items": [{"size": "small", "quantity": 1, "toppings": ["onions", "onions"]}]})


    def test_invalid_tips_get_specific_messages(self):
        cases = {
            "NaN": "valid number", "Infinity": "valid number", "abc": "valid number",
            "-1": "negative", "2.005": "2 decimal places",
        }
        for value, message in cases.items():
            for mode in ("dollars", "percentage"):
                with self.subTest(value=value, mode=mode), self.assertRaisesRegex(ValidationError, message):
                    normalize({"items": [{"size": "small", "quantity": 1}], "tip": {"mode": mode, "value": value}})

    def test_missing_tip_defaults_to_zero_but_malformed_tips_are_rejected(self):
        order = {"items": [{"size": "small", "quantity": 1}]}
        self.assertEqual(calculate(normalize(order)).tip, Decimal("0.00"))
        for tip in (None, False, 0, "", [], {}):
            with self.subTest(tip=tip), self.assertRaisesRegex(ValidationError, "Tip"):
                normalize({**order, "tip": tip})

    def test_ineligible_save5_explains_why_and_stays_attached(self):
        price = calculate(normalize({"items": [{"size": "small", "quantity": 1}], "promo_codes": ["SAVE5"]}))
        self.assertEqual(price.discount, Decimal("0.00"))
        self.assertEqual(price.promo_notes, ("SAVE5 needs a subtotal over $20.00, so it is not applied.",))

    def test_conflicting_promo_codes_are_rejected_in_either_order(self):
        for codes in (["SAVE5", "ILOVEPIZZA"], ["ilovepizza", " save5 "]):
            with self.subTest(codes=codes), self.assertRaisesRegex(ValidationError, "cannot be combined"):
                normalize({"items": [{"size": "large", "quantity": 2}], "promo_codes": codes})

    def test_promo_codes_are_trimmed_case_insensitive_and_deduplicated(self):
        order = normalize({"items": [{"size": "small", "quantity": 1}], "promo_codes": [" ilovepizza", "ILOVEPIZZA", ""]})
        self.assertEqual(order["promo_codes"], ["ILOVEPIZZA"])
        with self.assertRaisesRegex(ValidationError, "PIZZA4FREE is not valid"):
            normalize({"items": [{"size": "small", "quantity": 1}], "promo_codes": ["PIZZA4FREE"]})
