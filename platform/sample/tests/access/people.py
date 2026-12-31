"""Who calls the addresses of the shop."""

from checks_access import LEARNER, OWN, VISITOR, Caller, Scene
from django.contrib.auth import get_user_model
from shop.models import Order


def scene():
    """A visitor, a learner and an administrator, and one order."""
    people = get_user_model().objects
    return Scene(
        callers={
            VISITOR: Caller("shop.localhost"),
            LEARNER: Caller("shop.localhost", people.create_user("learner", "learner@example.com")),
            OWN: Caller("shop.localhost", people.create_superuser("admin", "admin@example.com")),
        },
        values={"pk": Order.objects.create(title="Zebra").pk},
        data={"POST /shop/order/<int:pk>/rename/": {"title": "New"}},
    )
