"""Pages of the shop."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_POST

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


@login_required
@require_POST
def rename(request, pk):
    """Only for staff. Looks at the data first, so the test has to send a title."""
    title = request.POST.get("title")
    if not title:
        return HttpResponseBadRequest()
    if not request.user.is_staff:
        return HttpResponseForbidden()
    Order.objects.filter(pk=pk).update(title=title)
    return JsonResponse({"title": title})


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
