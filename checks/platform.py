"""
Checks that need the real Open edX. They run inside the container that ``platform/start.sh`` starts, on LMS and Studio.

Each one runs on the version with the pull request, and only when it finds something also on the version before.
"""

import dataclasses
import json
from concurrent.futures import ThreadPoolExecutor

import yaml

from .core import TOOLS, CheckError, Problem, run

CONTAINER = "checks-platform"
PLATFORM = TOOLS.parent / "platform"
INSIDE = "/mnt/checks/platform/inside"
MARK = "=== result ==="
SERVICES = ("lms", "cms")
PYTEST = ["-p", "pytest_checks", "-p", "no:randomly", "-p", "no:cacheprovider", "--quiet", "--tb=short"]
PYTEST += ["--show-capture=no", "--disable-warnings", "--continue-on-collection-errors"]
PYTEST_ENDS = (0, 1, 2, 3, 5)


def loads(repo, _suspects=None):
    """Every module loads, and so does what a function imports only when it is called."""
    bring(repo)
    answers = _in_both(lambda service: _script(repo, service, "loads.py"))
    say_left_out({path for answer in answers.values() for path in answer["left_out"]})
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
    bring(repo)
    seen = set()
    for answer in _in_both(lambda service: _script(repo, service, "migrations.py")).values():
        for found in answer["problems"]:
            problem = _problem(found, found["fix"])
            if (problem.file, problem.identity) not in seen:
                seen.add((problem.file, problem.identity))
                yield problem


def access(repo):
    """Nobody can call an address they should not: a visitor, a learner, an administrator of another site."""
    bring(repo)
    folder = repo.settings.of("access", "folder", "tests/access")
    if not (repo.root / folder / "people.py").is_file():
        raise CheckError(f"The package does not say who calls its addresses: {folder}/people.py is missing.")
    listed = _open_on_purpose(repo, f"{folder}/open.yml")
    # An address that needs a package which is not here can only fail.
    not_here = tuple(f"No module named '{package}" for package in missing(repo))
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


def new_site(repo):
    """Tutor can set up a new site: every migration runs on an empty MySQL, for the LMS and then for Studio."""
    bring(repo)
    known = repo.settings.of("new-site", "known", [])
    for service in SERVICES:
        settings = {"DJANGO_SETTINGS_MODULE": f"{service}.envs.tutor.speed"}
        for stopped in _script(repo, service, "new_site.py", settings):
            file, line, function = stopped["place"] or ("README.md", 1, "")
            migration = stopped["migration"]
            text = f"The migration {migration} stops on a new site: {stopped['error']}" + (
                function and f" (in {function})"
            )
            fix = "Code that runs while a site is set up, such as a signal handler, cannot count on all tables."
            yield Problem(file, line, "setup-stops", text, fix, key=migration, known=migration in known)


def speed(repo):
    """No page and no API takes long when there is much data, in the database that "new-site" has set up."""
    bring(repo)
    folder = repo.settings.of("access", "folder", "tests/access")
    if not (repo.root / folder / "volume.py").is_file():
        raise CheckError(f"The package does not say what much data is: {folder}/volume.py is missing.")
    out = "/tmp/checks/speed"
    env = {
        **needs(repo),
        "CHECKS_ACCESS": folder,
        "CHECKS_SECONDS_PER_TEST": "3000",
        "DJANGO_SETTINGS_MODULE": "lms.envs.tutor.speed",
    }
    inside("lms", "rm", "-rf", out)
    said = run_pytest("lms", out, [f"{INSIDE}/test_speed.py"], INSIDE, "--migrations", "--reuse-db", env=env)
    measured = inside("lms", "sh", "-c", f"cat {out}/speed.json 2>/dev/null || true")
    if not measured:
        raise CheckError(f"The addresses could not be measured. Did the check new-site run first?\n{said[-4000:]}")
    rows = sorted(json.loads(measured), key=lambda row: -row["seconds"])
    print(f"{len(rows)} addresses, the slowest first:")
    for row in rows[:20]:
        print(f"{row['seconds']:7.2f} s {row['queries']:6} queries  /{row['route'].rstrip('$')}")
    most = {"seconds": repo.settings.of("speed", "seconds", 3), "queries": repo.settings.of("speed", "queries", 200)}
    known = repo.settings.of("speed", "known", [])
    for row in rows:
        if any(row[what] > most[what] for what in most):
            address = f"/{row['route'].rstrip('$')}"
            queries = "9,000 or more" if row["queries"] >= 9000 else row["queries"]  # Django keeps the last 9,000
            text = f"GET {address} takes {row['seconds']:.1f} seconds and {queries} queries when there is much data."
            fix = "Read only what the page shows, in pages, and with one query for all rows."
            yield Problem(row["file"], row["line"], "slow-address", text, fix, key=address, known=address in known)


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
    settings = {**needs(repo), "CHECKS_ACCESS": folder, "CHECKS_SECONDS_PER_TEST": "1500"}
    options = ["--show-capture=log", *(["-n", "2"] if service == "lms" else [])]
    inside(service, "rm", "-rf", out)
    said = run_pytest(service, out, [f"{INSIDE}/test_every_address.py"], INSIDE, *options, env=settings)
    halves = inside(service, "sh", "-c", f"cat {out}/access-*.json 2>/dev/null || true").splitlines()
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


def run_pytest(service, out, tests_, root, *options, env=None):
    """Run tests inside the platform. What they show is in the folder ``out`` afterwards."""
    return run(pytest_command(service, out, tests_, root, *options, env=env), ok=PYTEST_ENDS, both=True)


def pytest_command(service, out, tests_, root, *options, env=None):
    """The command for that. The tables are made from the models; only with the option "--migrations" by them."""
    values = {"CHECKS_OUT": out, **(env or {})}
    settings = values.get("DJANGO_SETTINGS_MODULE", f"{service}.envs.tutor.test")
    command = ["python", "-W", "ignore", "-m", "pytest", *tests_, f"--ds={settings}", "--nomigrations"]
    command += [f"--rootdir={root}", "-o", "addopts=", *PYTEST, *options]
    return _command(service, command, values)


def _in_both(function):
    """Ask the LMS and Studio at the same time: service -> answer."""
    with ThreadPoolExecutor(len(SERVICES)) as pool:
        return dict(zip(SERVICES, pool.map(function, SERVICES), strict=True))


def _script(repo, service, name, env=None):
    """Run one of the scripts in ``platform/inside`` and give its answer."""
    env = {**needs(repo), **(env or {})}
    said = inside(service, "python", "-W", "ignore", f"{INSIDE}/{name}", env=env, ok=(0, 1))
    if MARK not in said:
        raise CheckError(f"{name} stopped in {service.upper()}:\n{said[-3000:]}")
    return json.loads(said.rpartition(MARK)[2])


def inside(service, *command, env=None, ok=(0,)):
    """Run a command inside the container, with the settings of the service."""
    return run(_command(service, command, env), ok=ok, both=True)


def _command(service, command, env=None):
    values = {"SERVICE_VARIANT": service, "DJANGO_SETTINGS_MODULE": f"{service}.envs.tutor.test", **(env or {})}
    options = [part for name, value in values.items() for part in ("--env", f"{name}={value}")]
    return ["docker", "exec", *options, "--workdir", "/openedx/edx-platform", CONTAINER, *command]


def place(repo):
    """The package's folder in the container; the version before has the same one."""
    try:
        return run(["docker", "exec", CONTAINER, "printenv", "PACKAGE"]).strip()
    except CheckError as error:
        raise CheckError("Open edX is not running. Start it with platform/start.sh.") from error


def bring(repo):
    """Put this version of the package into the platform, unless it is there already."""
    folder = place(repo)
    here = run(["docker", "exec", CONTAINER, "cat", f"{folder}.version"], ok=(0, 1)).strip()
    if here != str(repo.root):
        run([PLATFORM / "bring.sh", repo.root, folder.rpartition("/")[2]])


def needs(repo):
    """Our other packages that may be missing here -> the files that need them, for the scripts inside."""
    packages = repo.settings.of("platform", "needs", {})
    files = {package: repo.files(*patterns) if patterns else [] for package, patterns in packages.items()}
    return {"CHECKS_NEEDS": json.dumps(files)}


def missing(repo):
    """Our other packages this one works with and that are not installed."""
    packages = repo.settings.of("platform", "needs", {})
    script = "import importlib.util, sys; print(*[n for n in sys.argv[1:] if importlib.util.find_spec(n) is None])"
    return inside("lms", "python", "-c", script, *packages).split() if packages else []


def left_out(repo):
    """The files whose package is not installed."""
    files = json.loads(needs(repo)["CHECKS_NEEDS"])
    return {path for package in missing(repo) for path in files[package]}


def say_left_out(files):
    """Tell in the log what nobody looked at."""
    if files:
        print(f"{len(files)} files are left out: they need another of our packages, which is not here.")


def _problem(found, fix):
    return Problem(found["file"], found["line"], found["rule"], found["message"], fix)
