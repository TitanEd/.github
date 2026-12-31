"""
Run one or more checks.

    python -m checks lint names --head ../my-repository --base ../my-repository-before

Without ``--base`` every problem is listed and nothing is rejected, except by checks in the mode "all".
"""

import argparse
import sys
from pathlib import Path

from . import report
from .core import Changes, CheckError, Repo, Result, Settings, compare
from .registry import CHECKS, IN_A_BROWSER, ON_THE_PLATFORM, WITH_TESTS, find


def run_check(name, head, base=None, commits=None):
    """Run one check on both versions of a repository."""
    head = Path(head).resolve()
    title, mode = name, "new"
    try:
        settings = Settings.read(head)
        check, mode = find(name, head), settings.mode(name)
        title = check.title
        changes = Changes(head, base, settings)
        here = Repo(head, settings)
        if check.of_changes:
            new = [found for function in check.functions for found in function(here, changes)] if base else []
            return Result(name, title, mode, new, [], compared=bool(base))
        if check.listed:
            found = _problems(check, here)
            new, old = [one for one in found if not one.known], [one for one in found if one.known]
            return Result(name, title, mode, new, old, compared=True)
        if check.slow:
            new, old = _in_two_steps(check, here, Repo(base, settings) if base else None, changes)
            return Result(name, title, mode, new, old, compared=bool(base))
        with_it = _problems(check, here)
        if commits and name == "secrets":
            with_it += _in_commits(head, settings, commits, with_it)
        if mode == "all":
            return Result(name, title, mode, with_it, [], compared=bool(base))
        before = []
        if base and with_it:
            touched = {old for new, old in changes.files.items() if old} if check.local else None
            before = _problems(check, Repo(base, settings, only=touched))
        # Without a version to compare with, everything counts as old: nobody has just added it.
        new, old = compare(with_it, before, changes, local=check.local) if base else ([], with_it)
        return Result(name, title, mode, new, old, compared=bool(base))
    except CheckError as error:
        return Result(name, title, mode, [], [], compared=bool(base), error=str(error))


def _problems(check, repo):
    return [found for function in check.functions for found in function(repo)]


def _in_two_steps(check, here, before, changes):
    """Look at the version before only for what may be new, as it costs minutes."""
    found = [problem for function in check.functions for problem in function(here, None)]
    if before is None:
        return [], found
    if not found:
        return [], []
    print(f"Looking for these {len(found)} in the version before …")
    new, old = compare(found, [one for function in check.functions for one in function(before, found)], changes)
    return (check.again(here, new) if check.again and new else new), old


def _in_commits(head, settings, commits, known):
    from .secrets import secrets_of_commits  # pylint: disable=import-outside-toplevel

    marks = {(found.file, found.key) for found in known}
    return [
        found for found in secrets_of_commits(Repo(head, settings), commits) if (found.file, found.key) not in marks
    ]


def _names():
    return (
        f"names of checks, or 'every' for {', '.join(CHECKS)}. By name only: {', '.join([*WITH_TESTS, *IN_A_BROWSER])}, and with a "
        f"running Open edX (platform/start.sh) {', '.join(ON_THE_PLATFORM)}."
    )


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checks", nargs="+", help=_names())
    parser.add_argument("--head", default=".", help="the repository, with the pull request")
    parser.add_argument("--base", help="the repository without the pull request")
    parser.add_argument("--commits", help="the commits of the pull request, as options of 'git log'")
    parser.add_argument("--out", help="folder for the results as files")
    chosen = parser.parse_args(arguments)
    names = list(CHECKS) if chosen.checks == ["every"] else chosen.checks
    rejected = []
    for name in names:
        result = run_check(name, chosen.head, chosen.base, chosen.commits)
        if len(names) > 1:
            print(f"\n== {result.title} ({name})")
        report.show(result, chosen.out)
        if result.rejects:
            rejected.append(name)
    if rejected:
        print(f"\nRejected by: {', '.join(rejected)}")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
