"""
The repository's own tests, and what they show: failures, repeated queries, and new code no test runs.

They run on LMS and Studio inside the container of ``platform.py``. Tests that need no Open edX run on this computer: the
setting "tests: here" names their folder, and the variable TESTS_HOME the environment with what they need.

Everything runs on the version with the pull request. Only what it shows runs again on the version before: the second
argument, ``suspects``, holds those problems.
"""

import json
import os

from . import platform
from .core import CheckError, Problem, fits, run

HERE = "here"
OUT = "/tmp/checks"  # inside the container too
TEST_FILES = ("test_*.py", "tests_*.py", "*_test.py", "*_tests.py", "tests.py")
FREE = 5  # a few lines without a test are fine, however small the pull request is


def tests(repo, suspects=None):
    """The package's own tests."""
    _prepare(repo)
    if suspects is None:
        failed = _run_tests(repo, _test_files(repo), "all")
    else:
        failed = _run_tests(repo, _by_service(repo, suspects), "before")
    for found in failed:
        yield Problem(
            found["file"],
            found["line"],
            "test-fails",
            f"{found['test'].partition('::')[2] or found['test']}: {found['message']}",
            "Correct the code, or the test when it asks for the wrong thing.",
            key=found["test"],
            shown_by=f"{found['service']} {found['test']}",
        )


def still_failing(repo, problems):
    """Those that fail a second time. A test that fails only sometimes says nothing about the pull request."""
    _prepare(repo)
    again = {found["test"] for found in _run_tests(repo, _by_service(repo, problems), "again")}
    for problem in problems:
        if problem.key not in again:
            print(f"  {problem.key} failed once and passed when it ran again.")
    return [problem for problem in problems if problem.key in again]


def repeated_queries(repo, suspects=None):
    """Queries that ran once for every row while the package's tests ran."""
    skip = repo.settings.of("repeated-queries", "skip", ["**/management/commands/**", "**/migrations/**"])
    name = "all"
    if suspects is not None:
        name = "before"
        _prepare(repo)
        _run_tests(repo, _by_service(repo, suspects), name)
    for row in (row for service in _services(repo) for row in _queries(name, service)):
        if fits(row["file"], skip) or "repeated-query:" in repo.line(row["file"], row["line"]):
            continue
        yield Problem(
            row["file"],
            row["line"],
            "query-for-every-row",
            f"{row['function']}() runs the same query {row['count']} times in one call: {row['query'][:160]}",
            "Load the rows at once (select_related, prefetch_related, in_bulk or one filter(pk__in=…)). When each query "
            "is needed, say why on the line: # repeated-query: reason",
            key=f"{row['function']} {row['table']}",
            size=row["count"],
            depends=tuple(tuple(place) for place in row["places"]),
            shown_by=f"{row['service']} {row['test']}",
        )


def tested(repo, changes):
    """Most of the new lines ran in the tests."""
    least = repo.settings.of("coverage", "least", 90)
    folder = repo.root / repo.settings.of("tests", HERE, "")
    ran, not_ran = 0, {}
    for name, lines in json.loads(_report(HERE, "coverage.json", "all"))["files"].items():
        path = str((folder / name).resolve().relative_to(repo.root))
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


def _services(repo):
    return (HERE,) if repo.settings.of("tests", HERE) else platform.SERVICES


def _prepare(repo):
    if _services(repo) == platform.SERVICES:
        platform.bring(repo)


def _test_files(repo):
    """The test files of each service. The setting "cms" names those that need Studio."""
    files = [path for path in repo.files(*TEST_FILES) if "/management/" not in path]
    files = [path for path in files if fits(path, repo.settings.of("tests", "only", ["**"]))]
    if _services(repo) == (HERE,):
        return {HERE: files}
    left_out = platform.left_out(repo).intersection(files)
    platform.say_left_out(left_out)
    files = [path for path in files if path not in left_out]
    for_studio = repo.settings.of("tests", "cms", [])
    return {
        "lms": [path for path in files if not fits(path, for_studio)],
        "cms": [path for path in files if fits(path, for_studio)],
    }


def _by_service(repo, suspects):
    """The tests that showed a problem, as far as this version has them."""
    names = {tuple(found.shown_by.split(" ", 1)) for found in suspects}
    names = [(service, test) for service, test in names if (repo.root / test.split("::")[0]).is_file()]
    return {service: sorted(test for its, test in names if its == service) for service in _services(repo)}


def _run_tests(repo, by_service, name):
    """Run tests and give those that fail."""
    failed = []
    for service, names in by_service.items():
        if not names:
            continue
        _shell(service, f"rm -rf {OUT}/{name}-{service}")
        said = _pytest(repo, service, names, name)
        print(f"::group::Log of the tests ({service.upper()})\n{said[-80000:]}\n::endgroup::")
        try:
            answer = json.loads(_report(service, "tests.json", name))
        except CheckError as error:
            raise CheckError(f"The tests did not run to the end:\n{said[-3000:]}") from error
        if name == "all":
            print(f"{service.upper()}: {answer['passed']} tests passed, {len(answer['failed'])} failed.")
        failed += [{**found, "service": service} for found in answer["failed"]]
    return failed


def _pytest(repo, service, names, name):
    """Run tests where they belong. Their reports are in the folder OUT afterwards."""
    out = f"{OUT}/{name}-{service}"
    options = ["-n", "auto"] if len(names) > 20 else []
    if service != HERE:
        root = platform.place(repo)
        names = [f"{root}/{test}" for test in names]
        return platform.run_pytest(service, out, names, root, *options, env=platform.needs(repo))
    if "TESTS_HOME" not in os.environ:
        raise CheckError("TESTS_HOME must name the environment with what the tests need (see pr-checks.yml).")
    if name == "all":
        packages = repo.settings.of("coverage", "of", [])
        options += [f"--cov={package}" for package in packages]
        options += [f"--cov-report=json:{out}/coverage.json"] if packages else []
    names = [repo.root / test for test in names]
    command = [f"{os.environ['TESTS_HOME']}/bin/python", "-W", "ignore", "-m", "pytest", *names]
    command += [f"--rootdir={repo.root}", *platform.PYTEST, *options]
    env = {"CHECKS_OUT": out, "PACKAGE": str(repo.root), "PYTHONPATH": str(platform.PLATFORM)}
    if "CHECKS_CPUS" in os.environ:
        env["PYTEST_XDIST_AUTO_NUM_WORKERS"] = os.environ["CHECKS_CPUS"]
    folder = repo.root / repo.settings.of("tests", HERE)
    return run(command, cwd=folder, env=env, ok=platform.PYTEST_ENDS, both=True)


def _shell(service, line):
    """Run a line of shell where the tests of this service run."""
    return run(["sh", "-c", line]) if service == HERE else platform.inside(service, "sh", "-c", line)


def _report(service, files, name):
    """What a run of the tests has left."""
    try:
        return _shell(service, f"cat {OUT}/{name}-{service}/{files}")
    except CheckError as error:
        raise CheckError("The check 'tests' has to run first: this one reads what the tests did.") from error


def _queries(name, service):
    """The repeated queries of a run of the tests, the worst one of each line."""
    if name == "all" and service != "cms":
        _report(service, "tests.json", name)  # says so when the tests have not run
    files = _shell(service, f"cat {OUT}/{name}-{service}/queries-*.json 2>/dev/null || true").splitlines()
    worst = {}
    for row in (row for text in files for row in json.loads(text)):
        place = row["file"], row["line"]
        if place not in worst or worst[place]["count"] < row["count"]:
            worst[place] = {**row, "service": service}
    return [worst[place] for place in sorted(worst)]
