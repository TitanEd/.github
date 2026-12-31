"""Pages of the shop."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse

from .models import Order


def orders(request):
    """Everybody can call this: a mistake."""
    return JsonResponse({"orders": titles()})


@login_required
def order(request, pk):
    """Only for staff."""
    if not request.user.is_staff:
        return HttpResponseForbidden()
    return JsonResponse({"title": Order.objects.get(pk=pk).title})


def prices(request):
    """Everybody may call this."""
    return JsonResponse({"prices": []})


@login_required
def report(request, kind):
    """Nobody has an example of ``kind``: a mistake."""
    from .reports import build

    if not request.user.is_staff:
        return HttpResponseForbidden()
    return JsonResponse({"report": build(kind)})


def titles():
    """One query for every order: a mistake."""
    return [Order.objects.get(pk=pk).title for pk in Order.objects.values_list("pk", flat=True)]
