"""What the scripts that run inside the platform share."""

import importlib.util
import json
import os
import pathlib
import re

PACKAGE = pathlib.Path(os.environ["PACKAGE"])
SERVICE = os.environ.get("SERVICE_VARIANT", "lms")
MARK = "=== result ==="
# Our packages use each other. Where one is missing, the files that need it are left out instead of failing.
# The setting "platform: needs" of the repository: package -> files that need it.
NEEDS = json.loads(os.environ.get("CHECKS_NEEDS") or "{}")
TESTS = re.compile(
    r"(^|/)(tests?|testing)(/|_[^/]*\.py$|\.py$)|(^|/)(conftest|factories|test_settings)\.py$|_tests?\.py$"
)


def root():
    """The folder the package's modules are in."""
    return PACKAGE if (PACKAGE / "setup.py").exists() else PACKAGE / "backend"


def relative(path):
    """A path as the repository names it, or None for a file that is not ours."""
    try:
        return str(pathlib.Path(path).resolve().relative_to(PACKAGE))
    except ValueError:
        return None


def sources():
    """The package's modules without its tests: file and dotted name."""
    top = root()
    for path in sorted(top.rglob("*.py")):
        inside = str(path.relative_to(top))
        if TESTS.search(inside) or "/" not in inside or "/migrations/" in inside or inside.startswith("scripts/"):
            continue
        name = inside.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
        if all(part.isidentifier() for part in name.split(".")):
            yield path, name


def our_apps():
    """The Django apps of the package this service has: folder -> app."""
    from django.apps import apps

    return {pathlib.Path(app.path): app for app in apps.get_app_configs() if relative(app.path)}


def is_missing(package):
    """Whether one of our other packages is not here."""
    return package in NEEDS and importlib.util.find_spec(package) is None


def left_out():
    """The files that need a package that is not here."""
    return {file for package, files in NEEDS.items() if is_missing(package) for file in files}


def give(result):
    """Hand the result to the check that started this script."""
    print(f"\n{MARK}\n{json.dumps(result)}")
