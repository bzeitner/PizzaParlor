from django.core.management.base import BaseCommand, CommandError

from orders.lifecycle import TransitionRefused, advance
from orders.models import Order


class Command(BaseCommand):
    help = "Advance an order one kitchen step: Not Started -> Started -> Ready for Pickup -> Delivered."

    def add_arguments(self, parser):
        parser.add_argument("order_id")

    def handle(self, *args, order_id, **options):
        try:
            order = advance(order_id)
        except (Order.DoesNotExist, ValueError):
            raise CommandError(f"No order {order_id}.") from None
        except TransitionRefused as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(f"{order.id}: {order.get_status_display()} (version {order.version})")
