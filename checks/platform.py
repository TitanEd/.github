"""
Checks that need the real Open edX. They run inside the container that ``platform/start.sh`` starts, on LMS and Studio.

Each one runs on the version with the pull request. Only when it finds something does it run again on the version
before, and only for what it found: the second argument, ``suspects``, holds those problems.
"""

import dataclasses
import json
from concurrent.futures import ThreadPoolExecutor

import yaml

from .core import TOOLS, CheckError, Problem, fits, run

CONTAINER = "checks-platform"
PLATFORM = TOOLS.parent / "platform"
INSIDE = "/mnt/checks/platform/inside"
MARK = "=== result ==="
SERVICES = ("lms", "cms")
TEST_FILES = ("test_*.py", "tests_*.py", "*_test.py", "*_tests.py", "tests.py")


def loads(repo, _suspects=None):
    """Every module loads, and so does what a function imports only when it is called."""
    _bring(repo)
    answers = _in_both(lambda service: _script(repo, service, "loads.py"))
    _say_left_out({path for answer in answers.values() for path in answer["left_out"]})
    tried, broken, late = {}, {}, {}
    for service, answer in answers.items():
        print(f"{service.upper()}: {len(answer['loaded'])} modules loaded.")
        for path in [*answer["loaded"], *(found["file"] for found in answer["problems"])]:
            tried.setdefault(path, set()).add(service)
        for found in answer["problems"]:
            if found["rule"] == "service-does-not-start":
                yield _problem(found, "The whole site would be down.")
            else:
                broken.setdefault(found["file"], {})[service] = found
        for found in answer["late"]:
            late.setdefault((found["file"], found["line"], found["message"]), set()).add(service)
    # Code may belong to one of the services only: it is broken when it fails in all that have it.
    for path, by_service in broken.items():
        if set(by_service) == tried[path]:
            yield _problem(next(iter(by_service.values())), "Correct it, or delete the file when nobody uses it.")
    for (path, line, message), services in late.items():
        if services == tried[path]:
            yield Problem(
                path,
                line,
                "import-leads-nowhere",
                message,
                "Correct the import. It fails when somebody uses the function.",
            )


def migrations(repo, _suspects=None):
    """Every change of a model has a migration, and Django finds nothing wrong."""
    _bring(repo)
    seen = set()
    for answer in _in_both(lambda service: _script(repo, service, "migrations.py")).values():
        for found in answer["problems"]:
            problem = _problem(found, found["fix"])
            if (problem.file, problem.identity) not in seen:
                seen.add((problem.file, problem.identity))
                yield problem


def tests(repo, suspects=None):
    """The package's own tests."""
    _bring(repo)
    if suspects is None:
        failed = _run_tests(repo, _test_files(repo), "all")
    else:
        failed = _run_tests(repo, _by_service(_names_in(repo, suspects)), "before")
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
    _bring(repo)
    again = {found["test"] for found in _run_tests(repo, _by_service(_names_in(repo, problems)), "again")}
    for problem in problems:
        if problem.key not in again:
            print(f"  {problem.key} failed once and passed when it ran again.")
    return [problem for problem in problems if problem.key in again]


def repeated_queries(repo, suspects=None):
    """Queries that ran once for every row while the package's tests ran."""
    skip = repo.settings.of("repeated-queries", "skip", ["**/management/commands/**", "**/migrations/**"])
    if suspects is None:
        rows = [row for service in SERVICES for row in _queries("all", service)]
    else:
        _bring(repo)
        _run_tests(repo, _by_service(_names_in(repo, suspects)), "before")
        rows = [row for service in SERVICES for row in _queries("before", service)]
    for row in rows:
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


def access(repo):
    """Nobody can call an address they should not: a visitor, a learner, an administrator of another site."""
    _bring(repo)
    folder = repo.settings.of("access", "folder", "tests/access")
    if not (repo.root / folder / "people.py").is_file():
        raise CheckError(f"The package does not say who calls its addresses: {folder}/people.py is missing.")
    listed = _open_on_purpose(repo, f"{folder}/open.yml")
    # An address that needs a package which is not here can only fail.
    not_here = tuple(f"No module named '{package}" for package in _missing(repo))
    seen = {}
    for rows in _in_both(lambda service: _answers(repo, service, folder)).values():
        for row in rows:
            row["address"] = "/" + row["route"].rstrip("$")
            for problem in _problems_of(row, folder):
                section, method = problem.key.split(" | ")[1:]
                if section == "crashes" and any(text in problem.message for text in not_here):
                    continue
                seen.setdefault((section, row["address"]), set()).add(method)
                if method in listed.get(section, {}).get(row["address"], ()):
                    continue
                known = method in listed.get("to correct", {}).get(row["address"], ())
                if known:
                    seen.setdefault(("to correct", row["address"]), set()).add(method)
                yield dataclasses.replace(problem, known=known)
    yield from _closed_since(repo, f"{folder}/open.yml", listed, seen)


# Who got in -> the section of the list for such addresses, the rule, what is wrong, how to correct it.
DOORS = {
    "visitor": (
        "everyone",
        "open-to-everyone",
        "Everybody on the internet can call {} without signing in.",
        "Ask for a login and the right permission.",
    ),
    "learner": (
        "signed in",
        "open-to-every-account",
        "Every account can call {}, whatever its role.",
        "Ask for the permission it needs, before anything else.",
    ),
    "administrator of another site": (
        "other sites",
        "open-to-other-sites",
        "An administrator of another site sees or changes data of this site with {}.",
        "Look only among the objects of the current site.",
    ),
}


def _problems_of(row, folder):
    """Everything one address shows. The key of a problem names the section of the list it can be allowed in."""
    for method, answers in row["answers"].items():
        name = f"{method} {row['address']}"
        for who, (section, rule, message, fix) in DOORS.items():
            if not answers.get(who, {}).get("open") or (who == "learner" and answers.get("visitor", {}).get("open")):
                continue
            allow = f"{fix} If it is meant to be open, add it to “{section}” in {folder}/open.yml with the reason."
            key = f"{name} | {section} | {method}"
            yield Problem(row["file"], row["line"], rule, message.format(name), allow, key=key)
        why = next((answer["why"] for answer in answers.values() if answer["why"]), "")
        if why:
            message = f"{name} without any data ends in a server error: {why}"
            fix = "Answer with 400 and say what is missing."
            key = f"{name} | crashes | {method}"
            yield Problem(row["file"], row["line"], "address-crashes", message, fix, key=key)
    for name in row["unknown"]:
        yield Problem(
            row["file"],
            row["line"],
            "address-without-example",
            f"Nobody tests whether {row['address']} is closed for others: there is no example of “{name}”.",
            f"Add one to {folder}/people.py.",
            key=f"{row['address']} | examples | {name}",
        )


def _answers(repo, service, folder):
    """Call every address of the service; one row for each."""
    out = f"/tmp/checks/access-{service}"
    settings = {**_needs(repo), "CHECKS_ACCESS": folder, "CHECKS_SECONDS_PER_TEST": "1500"}
    options = ["--show-capture=log", *(["-n", "2"] if service == "lms" else [])]
    _exec(service, "rm", "-rf", out)
    said = _pytest(service, out, [f"{INSIDE}/test_every_address.py"], INSIDE, *options, env=settings)
    halves = _exec(service, "sh", "-c", f"cat {out}/access-*.json 2>/dev/null || true").splitlines()
    if len(halves) != 2:
        raise CheckError(f"The addresses of {service.upper()} could not be called:\n{said[-3000:]}")
    rows = [row for half in halves for row in json.loads(half)]
    print(f"{service.upper()}: {len(rows)} addresses called.")
    return rows


def _open_on_purpose(repo, path):
    """Section -> address -> methods."""
    file = repo.root / path
    data = yaml.safe_load(file.read_text(encoding="utf-8")) if file.is_file() else {}
    unknown = set(data or {}) - {"everyone", "signed in", "other sites", "to correct"}
    if unknown:
        raise CheckError(f"{path}: unknown sections {', '.join(sorted(unknown))}")
    return {
        section: {address: set(methods.split()) for address, methods in (addresses or {}).items()}
        for section, addresses in (data or {}).items()
    }


def _closed_since(repo, path, listed, seen):
    """Lines of the list nobody needs any more. They would let the same address open again without anybody noticing."""
    lines = repo.read(path).splitlines() if (repo.root / path).is_file() else []
    for section, addresses in listed.items():
        for address, methods in addresses.items():
            unused = methods - seen.get((section, address), set())
            if unused:
                quoted = json.dumps(address)
                line = next((number for number, text in enumerate(lines, 1) if quoted in text), 1)
                yield Problem(
                    path,
                    line,
                    "list-out-of-date",
                    f"{' '.join(sorted(unused))} {address} is not open any more.",
                    f"Remove it from “{section}”.",
                )


def _test_files(repo):
    """The test files of each service. The setting "cms" names those that need Studio."""
    for_studio = repo.settings.of("tests", "cms", [])
    files = [path for path in repo.files(*TEST_FILES) if "/management/" not in path]
    left_out = _left_out(repo).intersection(files)
    _say_left_out(left_out)
    files = [path for path in files if path not in left_out]
    return {
        "lms": [path for path in files if not fits(path, for_studio)],
        "cms": [path for path in files if fits(path, for_studio)],
    }


def _names_in(repo, suspects):
    """The tests that showed a problem, as far as this version has them: service and name."""
    names = {tuple(found.shown_by.split(" ", 1)) for found in suspects}
    return [(service, test) for service, test in names if (repo.root / test.split("::")[0]).is_file()]


def _by_service(names):
    return {service: sorted(test for its, test in names if its == service) for service in SERVICES}


def _run_tests(repo, by_service, name):
    """Run tests and give those that fail."""
    failed = []
    for service in SERVICES:
        out = f"/tmp/checks/{name}-{service}"
        _exec(service, "rm", "-rf", out)
        tests_ = [f"{_place(repo)}/{test}" for test in by_service.get(service, [])]
        if not tests_:
            continue
        options = ["-n", "auto"] if len(tests_) > 20 else []
        said = _pytest(service, out, tests_, _place(repo), *options, env=_needs(repo))
        try:
            answer = json.loads(_exec(service, "cat", f"{out}/tests.json"))
        except CheckError as error:
            raise CheckError(f"The tests did not run to the end:\n{said[-3000:]}") from error
        if name == "all":
            print(f"{service.upper()}: {answer['passed']} tests passed, {len(answer['failed'])} failed.")
        failed += [{**found, "service": service} for found in answer["failed"]]
    return failed


def _queries(name, service):
    """The repeated queries of a run of the tests, the worst one of each line."""
    folder = f"/tmp/checks/{name}-{service}"
    try:
        _exec(service, "test", "-f", f"{folder}/tests.json")
    except CheckError as error:
        if name == "all" and service == "lms":
            raise CheckError("The check 'tests' has to run first: this one reads what the tests did.") from error
        return []
    files = _exec(service, "sh", "-c", f"cat {folder}/queries-*.json 2>/dev/null || true").splitlines()
    worst = {}
    for row in (row for text in files for row in json.loads(text)):
        place = row["file"], row["line"]
        if place not in worst or worst[place]["count"] < row["count"]:
            worst[place] = {**row, "service": service}
    return [worst[place] for place in sorted(worst)]


def _pytest(service, out, tests_, root, *options, env=None):
    command = ["python", "-W", "ignore", "-m", "pytest", *tests_, f"--ds={service}.envs.tutor.test", "--nomigrations"]
    command += [f"--rootdir={root}", "-o", "addopts=", "-p", "pytest_checks", "-p", "no:randomly"]
    command += ["-p", "no:cacheprovider", "--quiet", "--tb=short", "--show-capture=no", "--disable-warnings"]
    command += ["--continue-on-collection-errors", *options]
    said = _exec(service, *command, env={"CHECKS_OUT": out, **(env or {})}, ok=(0, 1, 2, 3, 5))
    print(f"::group::Log of the tests ({service.upper()})\n{said[-80000:]}\n::endgroup::")
    return said


def _in_both(function):
    """Ask the LMS and Studio at the same time: service -> answer."""
    with ThreadPoolExecutor(len(SERVICES)) as pool:
        return dict(zip(SERVICES, pool.map(function, SERVICES), strict=True))


def _script(repo, service, name):
    """Run one of the scripts in ``platform/inside`` and give its answer."""
    said = _exec(service, "python", "-W", "ignore", f"{INSIDE}/{name}", env=_needs(repo), ok=(0, 1))
    if MARK not in said:
        raise CheckError(f"{name} stopped in {service.upper()}:\n{said[-3000:]}")
    return json.loads(said.rpartition(MARK)[2])


def _exec(service, *command, env=None, ok=(0,)):
    values = {"SERVICE_VARIANT": service, "DJANGO_SETTINGS_MODULE": f"{service}.envs.tutor.test", **(env or {})}
    options = [part for name, value in values.items() for part in ("--env", f"{name}={value}")]
    whole = ["docker", "exec", *options, "--workdir", "/openedx/edx-platform", CONTAINER, *command]
    return run(whole, ok=ok, both=True)


def _place(repo):
    """The package's folder in the container; the version before has the same one."""
    try:
        return run(["docker", "exec", CONTAINER, "printenv", "PACKAGE"]).strip()
    except CheckError as error:
        raise CheckError("Open edX is not running. Start it with platform/start.sh.") from error


def _bring(repo):
    """Put this version of the package into the platform, unless it is there already."""
    place = _place(repo)
    here = run(["docker", "exec", CONTAINER, "cat", f"{place}.version"], ok=(0, 1)).strip()
    if here != str(repo.root):
        run([PLATFORM / "bring.sh", repo.root, place.rpartition("/")[2]])


def _needs(repo):
    """Our other packages that may be missing here -> the files that need them, for the scripts inside."""
    needs = repo.settings.of("platform", "needs", {})
    return {
        "CHECKS_NEEDS": json.dumps({package: repo.files(*files) if files else [] for package, files in needs.items()})
    }


def _missing(repo):
    """Our other packages this one works with and that are not installed."""
    needs = repo.settings.of("platform", "needs", {})
    script = "import importlib.util, sys; print(*[n for n in sys.argv[1:] if importlib.util.find_spec(n) is None])"
    return _exec("lms", "python", "-c", script, *needs).split() if needs else []


def _left_out(repo):
    """The files whose package is not installed."""
    files = json.loads(_needs(repo)["CHECKS_NEEDS"])
    return {path for package in _missing(repo) for path in files[package]}


def _say_left_out(files):
    if files:
        print(f"{len(files)} files are left out: they need another of our packages, which is not here.")


def _problem(found, fix):
    return Problem(found["file"], found["line"], found["rule"], found["message"], fix)
