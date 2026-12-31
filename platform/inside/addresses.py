"""Every address of the package in the running service: its route, its view and where that is written."""

import inspect

from checks_common import relative


def addresses():
    """Yield route, view and place for each of our addresses."""
    from django.urls import get_resolver

    yield from _walk(get_resolver(), "", ())


def _walk(resolver, before, outer):
    from django.urls import URLResolver

    for one in resolver.url_patterns:
        route = before + str(one.pattern).lstrip("^")
        if isinstance(one, URLResolver):
            yield from _walk(one, route, (*outer, one.pattern))
        else:
            place = _place(one.callback)
            if place:
                yield {
                    "route": route,
                    "patterns": (*outer, one.pattern),
                    "callback": one.callback,
                    "name": one.name,
                    "file": place[0],
                    "line": place[1],
                    "view": place[2],
                }


def _place(callback):
    """Our function or class behind the decorators, or None when the view is not ours."""
    seen = callback
    while seen is not None:
        view = getattr(seen, "view_class", None) or getattr(seen, "cls", None) or seen
        try:
            file = relative(inspect.getsourcefile(view))
            line = inspect.getsourcelines(view)[1]
        except (OSError, TypeError):
            file = None
        inner = getattr(seen, "__wrapped__", None)
        if file and (inner is None or inspect.isclass(view)):
            return file, line, getattr(view, "__qualname__", str(view))
        seen = inner
    return None
