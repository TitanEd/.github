"""
Run one or more checks.

    python -m checks lint names --head ../my-repository --base ../my-repository-before

Without ``--base`` every problem is listed and nothing is rejected, except by checks in the mode "all".
"""

import argparse
import sys
from pathlib import Path

from . import report
from .core import Changes, CheckError, DoesNotStart, Problem, Repo, Result, Settings, compare
from .registry import CHECKS, IN_A_BROWSER, ON_THE_PLATFORM, WITH_TESTS, find


def run_check(name, head, base=None, commits=None):
    """Run one check on both versions of a repository."""
    head = Path(head).resolve()
    title, mode = name, "new"
    try:
        settings = Settings.read(head)
        check, mode = find(name, head), settings.mode(name)
        title = check.title
        here, changes = Repo(head, settings), Changes(head, base, settings)
        try:
            new, old = _sort(check, here, changes, mode, commits if name == "secrets" else None)
        except DoesNotStart as error:
            if error.root == head:
                raise
            print(error)
            new, old = [_nothing_to_compare(name)], [] if check.of_changes else _problems(check, here)
        return Result(name, title, mode, new, old, compared=bool(base) or check.listed)
    except CheckError as error:
        return Result(name, title, mode, [], [], compared=bool(base), error=str(error))


def _sort(check, here, changes, mode, commits):
    """The problems the pull request adds, and those from before."""
    before = changes.before
    if check.of_changes:
        return [found for function in check.functions for found in function(here, changes)] if before else [], []
    if check.slow and not check.listed:
        return _in_two_steps(check, here, before, changes)
    found = _problems(check, here)
    if check.listed:
        return [one for one in found if not one.known], [one for one in found if one.known]
    if commits:
        found += _in_commits(here, commits, found)
    if mode == "all":
        return found, []
    # Without a version to compare with, everything counts as old: nobody has just added it.
    if not before or not found:
        return [], found
    if check.local:
        before = Repo(before.root, here.settings, only={old for old in changes.files.values() if old})
    return compare(found, _problems(check, before), changes, local=check.local)


def _nothing_to_compare(name):
    """The version before the pull request does not run, which is not the fault of the pull request."""
    said = "The version before the pull request does not start, so nobody knows what is new. All problems count as old."
    return Problem(".github/pages.yml", 1, "nothing-to-compare", said, "Look at them yourself.", key=name, hint=True)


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


def _in_commits(here, commits, known):
    """Passwords in the commits of the pull request that its last version does not show any more."""
    from .secrets import secrets_of_commits  # pylint: disable=import-outside-toplevel

    marks = {(found.file, found.key) for found in known}
    return [found for found in secrets_of_commits(here, commits) if (found.file, found.key) not in marks]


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
