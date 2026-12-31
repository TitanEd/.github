"""The list of checks. A repository can add its own in ``.github/checks/<name>.py`` (see README.md)."""

import importlib.util
import sys
from collections.abc import Callable
from dataclasses import dataclass

from . import (
    changed,
    clean,
    html,
    libraries,
    links,
    own_tests,
    pages,
    pictures,
    platform,
    python,
    queries,
    security,
    shell,
    syntax,
    templates,
    texts,
    translations,
    web,
)
from .core import CheckError
from .secrets import secrets


@dataclass(frozen=True)
class Check:
    """
    One named check: its functions each take a ``Repo`` and return problems.

    ``local`` says that every problem depends on its own file only. The version before the pull request is then only
    checked for the files the pull request changes.

    ``slow`` checks look at the version before only when they found something, and only for that: their functions take
    those problems as a second argument. ``again`` takes what is new and gives back what shows a second time.

    ``listed`` checks never look at it: the repository has a list of what is allowed and of the known problems.

    ``of_changes`` checks are about the change itself: their functions take the ``Changes`` as a second argument, and
    everything they find is new.
    """

    title: str
    functions: tuple
    local: bool = True
    slow: bool = False
    again: Callable | None = None
    listed: bool = False
    of_changes: bool = False


CHECKS = {
    "syntax": Check("Syntax of every file", (syntax.syntax,)),
    "secrets": Check("Passwords and keys in code", (secrets,)),
    "lint": Check(
        "Lint and format",
        (python.lint, python.formatting, web.lint_scripts, web.lint_styles, html.html, shell.lint_shell),
    ),
    "libraries": Check(
        "Known holes in libraries", (libraries.libraries, libraries.copied, libraries.versions), local=False
    ),
    "names": Check("Undefined libraries and names", (python.names, web.unknown_names)),
    "security": Check("Unsafe code", (security.security,)),
    "templates": Check("Unsafe values in templates", (templates.template_safety,)),
    "clean": Check("Copied or too complex code", (clean.size, clean.copies), local=False),
    "queries": Check("Slow queries", (queries.queries, templates.template_queries)),
    "texts": Check("Text without translation", (texts.texts,)),
    "translations": Check("New text translated", (translations.translations,), local=False),
    "links": Check("Links, files and pictures that do not exist", (links.links,), local=False),
    "outside-links": Check("Links to other websites", (links.outside_links,)),
    "pictures": Check("Broken and big pictures", (pictures.pictures,)),
    "old-migrations": Check("Migrations in use stay as they are", (changed.old_migrations,), of_changes=True),
}
# The repository's own tests, and what they show. They run inside Open edX unless the setting "tests: here" says no.
WITH_TESTS = {
    "tests": Check("The repo's own tests", (own_tests.tests,), slow=True, again=own_tests.still_failing),
    "repeated-queries": Check("Slow queries: one query for every row", (own_tests.repeated_queries,), slow=True),
    "coverage": Check("New code is tested", (own_tests.tested,), of_changes=True),
}
# These open the pages of .github/pages.yml in Chrome.
IN_A_BROWSER = {
    "pages": Check("Page test in a real browser", (pages.pages,), local=False),
    "screenshots": Check("Screenshots before and after", (pages.screenshots,), of_changes=True),
}
# These need a running Open edX (platform/start.sh).
ON_THE_PLATFORM = {
    "loads": Check("LMS and Studio start, and every module loads", (platform.loads,), slow=True),
    "migrations": Check("Database changes have a migration", (platform.migrations,), slow=True),
    "access": Check("API test as visitor, learner, other tenant", (platform.access,), listed=True),
    # These two need a MySQL as well. They take long: a weekly run is enough.
    "new-site": Check("A new site can be set up", (platform.new_site,), listed=True),
    "speed": Check("Every page with much data", (platform.speed,), listed=True),
}


def find(name, root):
    """The check with this name: one of ours, or one of the repository."""
    shared = {**CHECKS, **WITH_TESTS, **IN_A_BROWSER, **ON_THE_PLATFORM}
    if name in shared:
        return shared[name]
    file = root / ".github" / "checks" / f"{name}.py"
    if not file.is_file():
        raise CheckError(f"There is no check '{name}'.")
    spec = importlib.util.spec_from_file_location(f"own_check_{name.replace('-', '_')}", file)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True  # no __pycache__ among the files of the repository
    spec.loader.exec_module(module)
    known = ("LOCAL", "OF_CHANGES", "SLOW")
    about = {name.lower(): getattr(module, name) for name in known if hasattr(module, name)}
    return Check(module.TITLE, (module.check,), **{"local": False, **about})
