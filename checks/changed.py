"""Checks of the change itself: new code brings its tests, and migrations that servers have run stay as they are."""

import ast
import json

from .core import CheckError, Problem, fits

FREE = 5  # a few lines without a test are fine, however small the pull request is


def tested(repo, changes):
    """Most of the new lines ran in the tests. Reads the JSON report of coverage.py that the tests have just written."""
    report = repo.root / repo.settings.of("coverage", "report", "coverage.json")
    least = repo.settings.of("coverage", "least", 90)
    if not report.is_file():
        raise CheckError("The tests left no report of the lines they ran.")
    ran, not_ran = 0, {}
    for name, lines in json.loads(report.read_text(encoding="utf-8"))["files"].items():
        path = str((report.parent / name).resolve().relative_to(repo.root))
        new = changes.added.get(path, set())
        ran += len(new & set(lines["executed_lines"]))
        if missed := new & set(lines["missing_lines"]):
            not_ran[path] = sorted(missed)
    count = sum(map(len, not_ran.values()))
    share = 100 * ran // (ran + count) if ran + count else 100
    if count <= FREE or share >= least:
        return
    for path, lines in not_ran.items():
        said = f"No test runs {_ranges(lines)}. The tests run {share} % of the new lines; {least} % are needed."
        yield Problem(path, lines[0], "new-code-without-test", said, "Add tests for these lines.")


def _ranges(lines):
    """[1, 2, 3, 7] -> "lines 1-3, 7"."""
    groups = []
    for line in lines:
        if groups and groups[-1][1] == line - 1:
            groups[-1][1] = line
        else:
            groups.append([line, line])
    shown = [f"{first}-{last}" if last > first else str(first) for first, last in groups]
    return f"line{'s' if len(lines) > 1 else ''} {', '.join(shown[:12])}{' …' if len(shown) > 12 else ''}"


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
