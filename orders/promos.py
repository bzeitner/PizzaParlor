from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


class Promo:
    """A promo code.

    Subclasses decide whether the code applies to a pre-tax subtotal and how
    much it takes off. `excludes` names codes this one cannot be combined
    with; the check runs in both directions, so declaring it once is enough.
    """
    code = ""
    excludes = frozenset()

    def ineligible_reason(self, subtotal):
        """A customer-facing reason the code does not apply, or None."""
        return None

    def discount(self, subtotal):
        raise NotImplementedError


class PercentOff(Promo):
    def __init__(self, code, rate, excludes=()):
        self.code, self.rate, self.excludes = code, Decimal(rate), frozenset(excludes)

    def discount(self, subtotal):
        return (subtotal * self.rate).quantize(CENT, rounding=ROUND_HALF_UP)


class AmountOffOver(Promo):
    """Takes a fixed amount off when the subtotal is strictly over a threshold."""
    def __init__(self, code, amount, threshold, excludes=()):
        self.code, self.amount, self.threshold = code, Decimal(amount), Decimal(threshold)
        self.excludes = frozenset(excludes)

    def ineligible_reason(self, subtotal):
        if subtotal <= self.threshold:
            return f"{self.code} needs a subtotal over ${self.threshold:.2f}, so it is not applied."
        return None

    def discount(self, subtotal):
        return self.amount
