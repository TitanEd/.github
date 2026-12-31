"""What shows the pages of a version to a browser: a program of the repository, or the LMS in the throwaway Open edX."""

import contextlib
import json
import os
import shlex
import signal
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import platform
from .core import CheckError, DoesNotStart

START = 90  # seconds a program of the repository may need
START_LMS = 600
SITE = "/tmp/checks/site"  # in the container


@dataclass(frozen=True)
class Site:
    """Where the pages are. The LMS also says who opens them, what they show, and which there are."""

    address: str
    cookies: dict = field(default_factory=dict)  # person -> cookies
    values: dict = field(default_factory=dict)  # name in a path, such as course_id -> value
    pages: list = field(default_factory=list)
    missing: tuple = ()  # our other packages that are not here: what needs them cannot be judged


@contextlib.contextmanager
def serve(repo, settings, log):
    """Serve the pages of this version as long as the block runs."""
    if settings["server"] == "lms":
        with _lms(repo, settings, log) as site:
            yield site
    else:
        with _program(repo, settings, log):
            yield Site(settings["address"])


@contextlib.contextmanager
def _program(repo, settings, log):
    """The command of the settings, run in the folder of the repository."""
    address = settings["address"]
    if status(address):
        raise CheckError(f"Something else answers at {address} already.")
    command = shlex.split(settings["server"])
    with log.open("w") as output:
        program = subprocess.Popen(command, cwd=repo.root, start_new_session=True, stdout=output, stderr=output)
    try:
        _wait(repo, lambda: status(address), program, START, log)
        yield
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(program.pid, signal.SIGTERM)
        program.wait(timeout=20)


@contextlib.contextmanager
def _lms(repo, settings, log):
    """The LMS with this version, and with the people and objects of tests/access/people.py."""
    platform.bring(repo)
    platform.inside("lms", "rm", "-rf", SITE)
    env = {"DJANGO_SETTINGS_MODULE": "lms.envs.tutor.pages", "CHECKS_SECONDS_PER_TEST": "3000"}
    if "people" in settings:  # those of another of our packages
        env["PACKAGE"] = f"/mnt/{settings['people']}"
    command = platform.pytest_command("lms", SITE, [f"{platform.INSIDE}/test_serve.py"], platform.INSIDE, env=env)
    with log.open("w") as output:
        program = subprocess.Popen(command, stdout=output, stderr=output)
    read = f"cat {SITE}/site.json 2>/dev/null || true"
    try:
        said = _wait(repo, lambda: platform.inside("lms", "sh", "-c", read), program, START_LMS, log)
        yield Site(**json.loads(said), missing=tuple(platform.missing(repo)))
    finally:
        platform.inside("lms", "sh", "-c", f"kill $(cat {SITE}/pid) || true")
        program.wait(timeout=60)


def _wait(repo, answer, program, seconds, log):
    """Wait until the server answers."""
    end = time.monotonic() + seconds
    while not (said := answer()):
        if program.poll() is not None or time.monotonic() > end:
            raise DoesNotStart(repo.root, f"The server of the pages did not start: {log.read_text()[-3000:]}")
        time.sleep(0.3)
    return said


class _Stay(urllib.request.HTTPRedirectHandler):
    """An address that sends people on does answer."""

    def redirect_request(self, *args):
        return None


def status(address, cookies=None):
    """The status an address answers with; 0 when nobody is there."""
    host = urlsplit(address).netloc
    # Browsers know that names in .localhost are this computer; not every system does.
    here = address.replace(host, f"127.0.0.1:{host.rpartition(':')[2]}", 1) if ".localhost:" in host else address
    try:
        said = "; ".join(f"{name}={value}" for name, value in (cookies or {}).items())
        request = urllib.request.Request(here, headers={"Host": host, **({"Cookie": said} if said else {})})
        with urllib.request.build_opener(_Stay).open(request, timeout=30) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0
