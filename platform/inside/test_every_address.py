"""
Call every address of the package as different people, and write down who gets past the door.

Not a test in the usual sense: it only collects. The check "access" compares the answers with the package's list of
addresses that are open on purpose.
"""

import dataclasses
import importlib.util
import inspect
import itertools
import json
import logging
import os
import pathlib
import sys
from collections.abc import Iterable, Mapping
from unittest.mock import patch

from checks_access import LEARNER, OTHER_SITE, OWN, VISITOR
from checks_common import PACKAGE
from django.conf import settings
from django.core.paginator import Page
from django.db import transaction
from django.db.models import Model
from django.http import HttpRequest
from django.template import TemplateDoesNotExist
from django.test import Client
from django.urls.resolvers import RoutePattern
from django.utils.http import urlencode
from django.utils.regex_helper import normalize
from xmodule.modulestore.tests.django_utils import TEST_DATA_SPLIT_MODULESTORE, ModuleStoreTestCase

NIL = "00000000-0000-0000-0000-000000000000"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
OUT = pathlib.Path(os.environ.get("CHECKS_OUT", "/tmp/checks/access"))
FOLDER = PACKAGE / os.environ.get("CHECKS_ACCESS", "tests/access")


def _scene():
    spec = importlib.util.spec_from_file_location("people", FOLDER / "people.py")
    module = sys.modules["people"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.scene()


def _client(caller):
    """A browser on the caller's site, signed in as the caller."""
    from openedx.core.djangoapps.safe_sessions.middleware import SafeSessionMiddleware

    client = Client(raise_request_exception=False, HTTP_HOST=caller.host)
    if caller.user is not None:
        client.force_login(caller.user, backend="django.contrib.auth.backends.ModelBackend")
        SafeSessionMiddleware.update_with_safe_session_cookie(client.cookies, caller.user.pk)
    return client


def _methods(callback):
    """What the view answers to. A function may answer to anything: it gets a GET and a POST."""
    actions = getattr(callback, "actions", None)
    if actions:
        return [name.upper() for name in actions if name.upper() in METHODS]
    view = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
    if inspect.isclass(view):
        return [name for name in METHODS if hasattr(view, name.lower())]
    return ["GET", "POST"]


def _data(address, method, scene):
    """What the request sends, and how: an API gets JSON, a page gets a form."""
    data = scene.data.get(f"{method} /{address['route'].rstrip('$')}", {})
    if hasattr(address["callback"], "cls"):
        return json.dumps(data) if data else "", "application/json"
    return urlencode(data, doseq=True), "application/x-www-form-urlencoded"


def _path(patterns, route, scene):
    """The address with the values of the scene, and the parameters that had none (they get a one)."""
    path, unknown = "", []
    for pattern in patterns:
        if isinstance(pattern, RoutePattern):
            part = str(pattern)
            for name, converter in pattern.converters.items():
                value = scene.value(name, route)
                if value is None:
                    unknown.append(name)
                    value = NIL if "uuid" in type(converter).__name__.lower() else 1
                part = part.replace(f"<{_written(pattern, name)}>", str(converter.to_url(value)))
        else:
            template, names = normalize(pattern.regex.pattern)[0]
            values = {name: scene.value(name, route) for name in names if not name.startswith("_")}
            unknown += [name for name, value in values.items() if value is None]
            values = {name: 1 if value is None else value for name, value in values.items()}
            part = template % {**dict.fromkeys(names, ""), **values}
        path += part
    return "/" + path.lstrip("/"), unknown


def _written(pattern, name):
    for part in str(pattern).split("<")[1:]:
        inside = part.split(">")[0]
        if inside.split(":")[-1] == name:
            return inside
    return name


def _names_an_object(patterns, scene):
    """Whether the address has a parameter that stands for an object of a site."""
    names = [
        name for one in patterns for name in (one.converters if isinstance(one, RoutePattern) else one.regex.groupindex)
    ]
    return any(name not in scene.words for name in names)


def _is_open(response):
    """Whether the person got past the door. A wrong request (400) or an error (500) was past it."""
    code = response.status_code
    if code in (301, 302, 303, 307, 308):
        target = response.headers.get("Location", "")
        return not any(word in target for word in ("/login", "/signin", "/authn"))
    return code not in (401, 403, 404, 405, 410)


def _reaches_the_other_site(method, response, mark):
    """Whether somebody saw or changed what belongs to another site."""
    if not 200 <= response.status_code < 300:
        return False
    if method != "GET":
        return True
    body = b"".join(response.streaming_content) if response.streaming else response.content
    return mark.encode() in body


def _without_missing_templates(render, context_at):
    """The theme holds many of the pages and may not be here. Such a page shows everything its view gives to it."""

    def rendered(template_name, *args, **kwargs):
        try:
            return render(template_name, *args, **kwargs)
        except TemplateDoesNotExist:
            context = kwargs.get(context_at) or (args[0] if args else None)
            return "\n".join(_texts(context or {}))

    return rendered


def _texts(value, depth=0):
    """Everything a page could show of a value."""
    if depth > 5 or value is None or isinstance(value, HttpRequest) or callable(value):
        return
    if isinstance(value, (str, bytes, int, float)):
        yield str(value)
        return
    try:
        if isinstance(value, Mapping):
            parts = [*value.keys(), *value.values()]
        elif isinstance(value, Page):
            parts = value.object_list
        elif isinstance(value, Model) or dataclasses.is_dataclass(value):
            yield str(value)
            parts = [part for part in vars(value).values() if isinstance(part, str)]
        elif isinstance(value, Iterable):
            parts = value
        else:
            yield str(value)
            return
        for part in itertools.islice(parts, 100):
            yield from _texts(part, depth + 1)
    except Exception:  # noqa: BLE001 - a value nobody shows may not even work
        return


class EveryAddress(ModuleStoreTestCase):
    """See the module."""

    MODULESTORE = TEST_DATA_SPLIT_MODULESTORE
    CREATE_USER = False
    ENABLED_SIGNALS = ("course_published",)
    ENABLED_CACHES = tuple(settings.CACHES)

    def setUp(self):
        super().setUp()
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        from common.djangoapps.edxmako import shortcuts
        from django.template import loader

        for name, new in (
            # A refusal of the REST framework rolls back the request's transaction. Here that would be the test's own.
            ("rest_framework.views.set_rollback", lambda: None),
            (
                "common.djangoapps.edxmako.shortcuts.render_to_string",
                _without_missing_templates(shortcuts.render_to_string, "dictionary"),
            ),
            (
                "django.template.loader.render_to_string",
                _without_missing_templates(loader.render_to_string, "context"),
            ),
        ):
            patcher = patch(name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_first_half(self):
        self._collect(0)

    def test_second_half(self):
        self._collect(1)

    def _collect(self, half):
        from addresses import addresses

        rows = []
        # Django's own administration has its own door.
        ours = [address for address in addresses() if not address["route"].startswith("admin/")][half::2]
        if ours:
            scene = _scene()
            logging.disable(logging.CRITICAL)
            clients = {name: _client(caller) for name, caller in scene.callers.items()}
        for address in ours:
            path, unknown = _path(address["patterns"], address["route"], scene)
            row = {key: address[key] for key in ("route", "name", "file", "line", "view")}
            row.update(path=path, unknown=unknown, answers={})
            for method in _methods(address["callback"]):
                # When the address names no object, only what a page shows can belong to another site.
                asked = (VISITOR, LEARNER, OTHER_SITE, OWN)
                if method != "GET" and not _names_an_object(address["patterns"], scene):
                    asked = (VISITOR, LEARNER, OWN)
                request = method, path, *_data(address, method, scene)
                row["answers"][method] = {
                    name: self._ask(clients[name], request, scene.mark if name == OTHER_SITE else None)
                    for name in asked
                    if name in clients
                }
            rows.append(row)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"access-{half}.json").write_text(json.dumps(rows) + "\n")

    @staticmethod
    def _ask(client, request, mark):
        """One call. Nothing it changes stays."""
        with transaction.atomic():
            response = client.generic(*request)
            is_open = _is_open(response) if mark is None else _reaches_the_other_site(request[0], response, mark)
            transaction.set_rollback(True)
        error = getattr(response, "exc_info", None)
        why = f"{error[0].__name__}: {error[1]}"[:200] if error and response.status_code == 500 else ""
        return {"code": response.status_code, "open": is_open, "why": why}
