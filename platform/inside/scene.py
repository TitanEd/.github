"""The people of ``tests/access/people.py``, their browsers, and the addresses with the values of their objects."""

import importlib.util
import os
import random
import sys

from checks_common import PACKAGE
from django.test import Client
from django.urls.resolvers import RoutePattern
from django.utils.regex_helper import normalize

NIL = "00000000-0000-0000-0000-000000000000"
FOLDER = PACKAGE / os.environ.get("CHECKS_ACCESS", "tests/access")


def load(name):
    """One of the files that say who calls the addresses, as a module."""
    spec = importlib.util.spec_from_file_location(name, FOLDER / f"{name}.py")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_scene():
    """Make the people and objects of the package."""
    people = load("people")
    random.seed(1)  # the same names every time
    return people.scene()


def browser(caller):
    """A browser on the caller's site, signed in as the caller."""
    from openedx.core.djangoapps.safe_sessions.middleware import SafeSessionMiddleware

    client = Client(raise_request_exception=False, HTTP_HOST=caller.host)
    if caller.user is not None:
        client.force_login(caller.user, backend="django.contrib.auth.backends.ModelBackend")
        SafeSessionMiddleware.update_with_safe_session_cookie(client.cookies, caller.user.pk)
    return client


def path_of(patterns, route, scene):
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
