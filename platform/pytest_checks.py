"""
A pytest plugin for the tests of our packages.

* A test cannot reach the network: a call to an outside service fails at once instead of waiting.
* A test that takes longer than CHECKS_SECONDS_PER_TEST is stopped.
* Into the folder CHECKS_OUT it writes tests.json (which tests failed, and where) and queries-*.json (database queries
  our code repeats for every row).
"""

import collections
import json
import os
import pathlib
import re
import signal
import socket
import sys

import pytest

PACKAGE = os.environ.get("PACKAGE", "").rstrip("/") + "/"
OUT = os.environ.get("CHECKS_OUT", "")
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
SECONDS = int(os.environ.get("CHECKS_SECONDS_PER_TEST", "90"))
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1", os.environ.get("EDXAPP_TEST_MONGO_HOST", "localhost")}
# From this number on, the same query from the same line counts as repeated for every row.
REPEATED = 4

_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_getaddrinfo = socket.getaddrinfo
_allowed_addresses = set()


class NetworkUsed(ConnectionRefusedError):
    """A test tried to reach something outside."""


def _refuse(host):
    raise NetworkUsed(f"Tests cannot reach the network ({host}). Replace this call in the test.")


def _guarded_getaddrinfo(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name not in ALLOWED_HOSTS and name is not None:
        _refuse(name)
    found = _getaddrinfo(host, *args, **kwargs)
    _allowed_addresses.update(entry[4][0] for entry in found)
    return found


def _check_address(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        host = address[0]
        if host not in ALLOWED_HOSTS and host not in _allowed_addresses:
            _refuse(host)


def _guarded_connect(sock, address):
    _check_address(sock, address)
    return _connect(sock, address)


def _guarded_connect_ex(sock, address):
    _check_address(sock, address)
    return _connect_ex(sock, address)


class QueryWatch:
    """Counts how often a line of our code runs the same query within one call from a test."""

    def __init__(self):
        self.counts = collections.Counter()
        self.repeated = {}
        self.calls = []

    def __call__(self, execute, sql, params, many, context):
        frames = self._our_frames()
        if frames and sql.lstrip().upper().startswith("SELECT"):
            innermost, outermost = frames[0], frames[-1]
            # The frame is kept until the test ends, so that its id is not used again for another call.
            self.calls.append(outermost)
            place = innermost.f_code.co_filename, innermost.f_lineno
            call = (*place, id(outermost), sql)
            self.counts[call] += 1
            if self.counts[call] >= max(REPEATED, self.repeated.get(place, {"count": 0})["count"]):
                self.repeated[place] = {
                    "file": place[0][len(PACKAGE) :],
                    "line": place[1],
                    "function": innermost.f_code.co_qualname,
                    "count": self.counts[call],
                    "query": sql[:300],
                    "table": _table(sql),
                    "places": [_lines_of(frame.f_code) for frame in frames],
                }
        return execute(sql, params, many, context)

    @staticmethod
    def _our_frames():
        """The functions of ours that are running, the innermost first."""
        frame = sys._getframe(2)
        frames = []
        while frame is not None:
            name = frame.f_code.co_filename
            if name.startswith(PACKAGE) and "/site-packages/" not in name and not _is_test(name):
                frames.append(frame)
            frame = frame.f_back
        return frames


def _table(sql):
    found = re.search(r'\bFROM "?(\w+)', sql)
    return found[1] if found else ""


def _lines_of(code):
    """The file of a function, and its first and last line."""
    last = max((line for _, _, line in code.co_lines() if line), default=code.co_firstlineno)
    return [code.co_filename[len(PACKAGE) :], code.co_firstlineno, last]


def _is_test(path):
    name = path.rsplit("/", 1)[-1]
    return (
        "/tests/" in path or name.startswith(("test_", "tests")) or name in ("conftest.py", "factories.py", "people.py")
    )


_repeated = {}
_outcome = {"passed": 0, "failed": []}


def pytest_configure(config):
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    socket.getaddrinfo = _guarded_getaddrinfo


def pytest_unconfigure(config):
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.getaddrinfo = _getaddrinfo


def _too_slow(signum, frame):
    raise TimeoutError(f"The test takes longer than {SECONDS} seconds.")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    before = signal.signal(signal.SIGALRM, _too_slow)
    signal.alarm(SECONDS)
    try:
        return (yield)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def _uses_django():
    try:
        from django.conf import settings
    except ImportError:
        return False
    return settings.configured


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    if not _uses_django():
        return (yield)
    from django.db import connection

    watch = QueryWatch()
    with connection.execute_wrapper(watch):
        result = yield
    bigger = {
        place: {**row, "test": item.nodeid}
        for place, row in watch.repeated.items()
        if row["count"] > _repeated.get(place, {"count": 0})["count"]
    }
    if bigger:
        _repeated.update(bigger)
        # Written at once: a later test may take the whole process down.
        _write(f"queries-{WORKER}.json", [_repeated[place] for place in sorted(_repeated)])
    return result


def pytest_runtest_logreport(report):
    if report.failed:
        _outcome["failed"].append(_failure(report))
    elif report.passed and report.when == "call":
        _outcome["passed"] += 1


def pytest_collectreport(report):
    if report.failed:
        _outcome["failed"].append(_failure(report))


def _failure(report):
    """What failed, and the last line of the test's own file on the way to the error."""
    file = report.nodeid.partition("::")[0]
    line = (getattr(report, "location", None) or (file, 0))[1] or 0
    line += 1
    entries = getattr(getattr(report.longrepr, "reprtraceback", None), "reprentries", [])
    for entry in entries:
        place = getattr(entry, "reprfileloc", None)
        if place and (str(place.path).endswith(file) or file.endswith(f"/{place.path}")):
            line = place.lineno
    crash = getattr(report.longrepr, "reprcrash", None)
    said = crash.message if crash else _errors_in(str(report.longrepr))
    return {"test": report.nodeid, "file": file, "line": line, "message": " ".join(said.split())[:300]}


def _errors_in(text):
    """Pytest marks the lines of the error itself with an E."""
    marked = [line[1:].strip() for line in text.splitlines() if line.startswith("E ")]
    return " ".join(marked[-3:]) or text[-300:]


def pytest_sessionfinish(session):
    if WORKER == "main":
        _write("tests.json", _outcome)


def _write(name, data):
    if OUT:
        folder = pathlib.Path(OUT)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(data) + "\n")
