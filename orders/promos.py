from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


class Promo:
    """A promo code. Subclasses decide how much it takes off the pre-tax subtotal."""
    code = ""

    def discount(self, subtotal):
        raise NotImplementedError


class PercentOff(Promo):
    def __init__(self, code, rate):
        self.code, self.rate = code, Decimal(rate)

    def discount(self, subtotal):
        return (subtotal * self.rate).quantize(CENT, rounding=ROUND_HALF_UP)


class AmountOffOver(Promo):
    """Takes a fixed amount off when the subtotal is strictly over a threshold."""
    def __init__(self, code, amount, threshold):
        self.code, self.amount, self.threshold = code, Decimal(amount), Decimal(threshold)

    def discount(self, subtotal):
        return self.amount if subtotal > self.threshold else Decimal("0.00")
