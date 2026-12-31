"""
Open every page and API of the package with much data in the database, and write down how long each takes.

Not a test in the usual sense: it only measures. The check "speed" compares the times with its limits. The database is a
MySQL that has run every migration of the platform and of our packages, as that of a new site.
"""

import inspect
import json
import logging
import os
import pathlib
import time
from collections.abc import Iterator, Mapping

import stand_ins
from addresses import addresses
from checks_access import LEARNER, OWN, VISITOR
from django.conf import settings
from django.core.cache import caches
from django.core.paginator import Page
from django.db import connection, reset_queries, transaction
from django.db.models import QuerySet
from django.test.utils import CaptureQueriesContext
from scene import browser, load, load_scene, path_of
from xmodule.modulestore.tests.django_utils import TEST_DATA_SPLIT_MODULESTORE, ModuleStoreTestCase

OUT = pathlib.Path(os.environ.get("CHECKS_OUT", "/tmp/checks/speed"))


class Speed(ModuleStoreTestCase):
    """See the module."""

    MODULESTORE = TEST_DATA_SPLIT_MODULESTORE
    CREATE_USER = False
    ENABLED_SIGNALS = ("course_published",)
    ENABLED_CACHES = tuple(settings.CACHES)

    def test_speed(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        stand_ins.start(self, _read)
        scene = load_scene()
        load("volume").fill(scene)
        rows = []
        for address in addresses():
            view = getattr(address["callback"], "view_class", None) or getattr(address["callback"], "cls", None)
            path, unknown = path_of(address["patterns"], address["route"], scene)
            if unknown or address["route"].startswith("admin/") or (inspect.isclass(view) and not hasattr(view, "get")):
                continue
            answers = [_measure(who, scene.callers[who], path) for who in (OWN, LEARNER)]
            if not any(answers):
                answers = [_measure(VISITOR, scene.callers[VISITOR], path)]
            slowest = max(filter(None, answers), key=lambda one: one["seconds"], default=None)
            if slowest:
                rows.append({**{key: address[key] for key in ("route", "file", "line")}, **slowest})
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "speed.json").write_text(json.dumps(rows))


def _read(value, depth=0):
    """A page whose template is not here: read the lists its view gives to it, as the template would."""
    if isinstance(value, Mapping):
        value = value.values()
    elif not isinstance(value, (QuerySet, Page, Iterator, list, tuple)):
        return ""
    if depth < 4:
        for part in value:
            _read(part, depth + 1)
    return ""


def _measure(name, caller, path):
    """How long a person waits for the address, or None when it is not for them."""
    seconds, queries, status = _ask(caller, path)
    if 1 < seconds < 10:  # the first time may include the preparation of a template
        seconds, queries, status = _ask(caller, path)
    return {"who": name, "seconds": seconds, "queries": queries} if status == 200 else None


def _ask(caller, path):
    """One call with empty caches, as after a night without visitors. Nothing it changes stays."""
    for name in settings.CACHES:
        caches[name].clear()
    client = browser(caller)
    reset_queries()  # Django keeps the last 9,000
    with transaction.atomic(), CaptureQueriesContext(connection) as asked:
        start = time.perf_counter()
        response = client.get(path)
        if response.streaming:
            b"".join(response.streaming_content)
        seconds = time.perf_counter() - start
        transaction.set_rollback(True)
    return seconds, len(asked), response.status_code
