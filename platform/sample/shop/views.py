"""Pages of the shop."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_POST

from .models import Order

ABOUT = """<!doctype html><html lang="en"><head><title>Shop</title></head>
<body><main><h1>About the shop</h1><img src="/static/shop.png" alt="The shop" width="90" height="60"></main></body></html>
"""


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


def about(request):
    """Everybody may open this page. Its picture is not there: a mistake."""
    return HttpResponse(ABOUT)


def titles():
    """One query for every order: a mistake."""
    return [Order.objects.get(pk=pk).title for pk in Order.objects.values_list("pk", flat=True)]
