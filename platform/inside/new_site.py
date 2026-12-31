"""
Set up the database of a new site: every migration of the platform and of our packages, on an empty MySQL.

When one stops, this says which one and goes on without our signal handlers.
"""

import io
import re
import sys
import traceback
import weakref

import django
from checks_common import SERVICE, give, relative


def main():
    """Print every migration that stops."""
    django.setup()
    from django.db import connection

    if SERVICE == "lms":
        name = connection.settings_dict["NAME"]
        with connection._nodb_cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS `{name}`")
            cursor.execute(f"CREATE DATABASE `{name}`")
    stopped = []
    while problem := _migrate():
        stopped.append(problem)
        if len(stopped) == 2:
            break
        _without_our_handlers()
    give(stopped)


def _migrate():
    """Run the migrations. When one stops: its name, the error behind it, and the first line of ours before it."""
    from django.core.management import call_command

    said = io.StringIO()
    try:
        call_command("migrate", stdout=said, no_color=True)
        return None
    except Exception as error:  # noqa: BLE001 - whatever it is, it is what we look for
        ours = [
            (file, frame.lineno, frame.name)
            for frame in traceback.extract_tb(error.__traceback__)
            if (file := relative(frame.filename))
        ]
        while error.__cause__:
            error = error.__cause__
        applied = re.findall(r"Applying (\S+?)\.\.\.", said.getvalue())
        return {
            "migration": applied[-1] if applied else "",
            "error": f"{type(error).__name__}: {error}"[:300],
            "place": ours[0] if ours else None,
        }


def _without_our_handlers():
    from django.db.models import signals

    for signal in (signals.pre_save, signals.post_save, signals.pre_delete, signals.post_delete, signals.m2m_changed):
        signal.receivers = [row for row in signal.receivers if not _is_ours(row[1])]
        signal.sender_receivers_cache.clear()


def _is_ours(receiver):
    """Whether it is one of our functions. Django keeps most of them as weak references."""
    function = receiver() if isinstance(receiver, weakref.ReferenceType) else receiver
    module = sys.modules.get(getattr(function, "__module__", None) or "")
    return bool(relative(getattr(module, "__file__", None) or "/"))


if __name__ == "__main__":
    main()
