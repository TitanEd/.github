"""
Our pages for a browser: an LMS with the people and objects of the access test, until somebody stops it.

Not a test in the usual sense. The check "pages" starts it and reads from site.json which pages there are.
"""

import inspect
import json
import logging
import os
import pathlib
import threading
import time
from datetime import UTC, datetime

from addresses import addresses
from checks_access import LEARNER, OWN, VISITOR
from django.conf import settings
from django.contrib.admindocs.views import simplify_regex
from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.db import connections, transaction
from django.http import Http404, HttpResponseNotFound
from django.test.testcases import LiveServerThread, QuietWSGIRequestHandler
from freezegun import freeze_time
from scene import browser, load_scene, path_of
from xmodule.modulestore.tests.django_utils import TEST_DATA_SPLIT_MODULESTORE, ModuleStoreTestCase

OUT = pathlib.Path(os.environ.get("CHECKS_OUT", "/tmp/checks/site"))
LONGEST = 1800  # seconds
# Who opens a page: the first of them that may.
PEOPLE = {"visitor": VISITOR, "learner": LEARNER, "administrator": OWN}


class Files(StaticFilesHandler):
    """The style sheets, scripts and pictures. The platform's page for a missing one needs a person and a site."""

    def get_response(self, request):
        try:
            return self.serve(request)
        except Http404:
            return HttpResponseNotFound("There is no such file.")


class OneByOne:
    """Answers one request after the other: all of them use the same connection to the database in memory."""

    def __init__(self, application):
        self.application = Files(application)
        self.lock = threading.Lock()

    def __call__(self, environ, start_response):
        with self.lock:
            answer = self.application(environ, start_response)
            try:
                return [b"".join(answer)]
            finally:
                answer.close()


class Server(LiveServerThread):
    """Starts on the port at once. Django's own would wait a minute after the server of the other version."""

    def _create_server(self, connections_override=None):
        address = (self.host, self.port)
        return self.server_class(address, QuietWSGIRequestHandler, connections_override=connections_override)


class Serve(ModuleStoreTestCase):
    """See the module."""

    MODULESTORE = TEST_DATA_SPLIT_MODULESTORE
    CREATE_USER = False
    ENABLED_SIGNALS = ("course_published",)
    ENABLED_CACHES = tuple(settings.CACHES)

    def test_serve(self):
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "pid").write_text(str(os.getpid()))
        # It stays noon: two versions show the same times.
        clock = freeze_time(datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0))
        clock.start()
        self.addCleanup(clock.stop)
        scene = load_scene()
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        clients = {name: browser(scene.callers[who]) for name, who in PEOPLE.items()}
        host = scene.callers[VISITOR].host.partition(":")[0]
        site = {
            "address": f"http://{host}:{settings.PORT}",
            "cookies": {name: _cookies(client) for name, client in clients.items()},
            "values": {name: str(value) for name, value in {**scene.words, **scene.values}.items()},
            "pages": list(_pages(scene, clients)),
        }
        same = {one.alias: one for one in connections.all()}
        for connection in same.values():
            connection.inc_thread_sharing()
        server = Server("0.0.0.0", OneByOne, connections_override=same, port=settings.PORT)
        server.daemon = True
        server.start()
        server.is_ready.wait()
        if server.error:
            raise server.error
        # Under another name first: whoever waits for the file never sees half of it.
        (OUT / "site.new").write_text(json.dumps(site))
        (OUT / "site.new").rename(OUT / "site.json")
        time.sleep(LONGEST)


def _cookies(client):
    """Those of a person. An account keeps the last language somebody asked for, so every page has to name one."""
    own = {name: one.value for name, one in client.cookies.items()}
    return {settings.LANGUAGE_COOKIE_NAME: "en", **own}


def _pages(scene, clients):
    """Every page of the package: its address, who opens it, and where its view is."""
    for address in addresses():
        view = getattr(address["callback"], "view_class", None) or getattr(address["callback"], "cls", None)
        path, unknown = path_of(address["patterns"], address["route"], scene)
        if unknown or address["route"].startswith("admin/") or (inspect.isclass(view) and not hasattr(view, "get")):
            continue
        for name, client in clients.items():
            with transaction.atomic():
                answer = client.get(path)
                is_page = answer.headers.get("Content-Type", "").startswith("text/html") and (
                    answer.status_code == 500 or (answer.status_code == 200 and b"<html" in answer.content)
                )
                transaction.set_rollback(True)
            if is_page:
                error = getattr(answer, "exc_info", None)
                why = f"{error[0].__name__}: {error[1]}"[:200] if error else ""
                yield {"name": simplify_regex(address["route"]), "path": path, "as": name, "why": why}
                break
