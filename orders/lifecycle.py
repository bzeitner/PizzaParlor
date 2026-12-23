"""Restaurant-side status changes, shared by the API and the advance_order command."""
from django.db.models import F

from .models import Order, OrderStatus

NEXT_STATUS = {
    OrderStatus.NOT_STARTED: OrderStatus.STARTED,
    OrderStatus.STARTED: OrderStatus.READY,
    OrderStatus.READY: OrderStatus.DELIVERED,
}


class TransitionRefused(Exception):
    def __init__(self, order, message):
        super().__init__(message)
        self.order = order


def advance(order_id, expected_version=None):
    """Move an order one step along the kitchen flow.

    The update is conditional on the status that was read (and on the version,
    if given), so it cannot overwrite a cancel or update that lands first.
    Raises Order.DoesNotExist or TransitionRefused.
    """
    order = Order.objects.get(pk=order_id)
    next_status = NEXT_STATUS.get(order.status)
    if next_status is None:
        raise TransitionRefused(order, f"The order is {order.get_status_display()} and cannot be advanced.")
    match = Order.objects.filter(pk=order.pk, status=order.status)
    if expected_version is not None:
        match = match.filter(version=expected_version)
    if not match.update(status=next_status, version=F("version") + 1):
        raise TransitionRefused(Order.objects.get(pk=order.pk), "The order changed before it could be advanced.")
    return Order.objects.get(pk=order.pk)
