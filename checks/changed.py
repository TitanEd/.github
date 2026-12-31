"""A check of the change itself: migrations that servers have run stay as they are."""

import ast

from .core import Problem, fits


def old_migrations(repo, changes):
    """A server runs each migration once: what changes in it later reaches only new servers."""
    patterns = ["**/migrations/0*.py", "**/migrations/1*.py"]
    fix = "Leave it as it was, and write a new migration."
    for path, before in changes.files.items():
        if before and fits(before, patterns) and _code(changes.before.read(before)) != _code(repo.read(path)):
            line = min(changes.added.get(path) or {1})
            yield Problem(
                path, line, "migration-changed", "Servers that have run this migration will not run it again.", fix
            )
        elif before and before != path and fits(before, patterns):
            yield Problem(path, 1, "migration-renamed", "Servers would run it a second time under its new name.", fix)
    for path in sorted(changes.deleted):
        if fits(path, patterns):
            yield Problem(path, 1, "migration-deleted", "Servers that have run this migration still know it.", fix)


def _code(source):
    """What the code does, without remarks and spaces."""
    try:
        return ast.dump(ast.parse(source))
    except SyntaxError:
        return source
