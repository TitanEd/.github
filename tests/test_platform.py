"""The checks that need Open edX, with the platform's answers made up."""

import json

import pytest

from checks import platform
from checks.__main__ import run_check

SETTINGS = """
settings:
  tests: {cms: ["*studio*"]}
  platform:
    needs:
      other_package: ["shop/tests/test_other.py"]
"""
OPEN = """
everyone:
  "/shop/prices/": GET  # a public page
to correct:
  "/shop/orders/": GET
"""
WEEKLY = """
settings:
  new-site: {known: [shop.0002_prices]}
  speed: {seconds: 2, known: ["/shop/report/"]}
"""


class FakePlatform:
    """Answers instead of the container. ``at`` is the version that was brought last."""

    def __init__(self, monkeypatch):
        self.at = "head"
        self.failing = {"head": {}, "base": {}}  # version -> test -> message
        self.queries = {"head": [], "base": []}
        self.scripts = {}
        self.addresses = {"lms": [], "cms": []}
        self.times = []
        self.asked = []
        monkeypatch.setattr(platform, "bring", self._bring)
        monkeypatch.setattr(platform, "place", lambda repo: "/mnt/shop")
        monkeypatch.setattr(
            platform,
            "missing",
            lambda repo: list(repo.settings.of("platform", "needs", {})),
        )
        monkeypatch.setattr(
            platform,
            "_script",
            lambda repo, service, name, env=None: self.scripts[service],
        )
        monkeypatch.setattr(platform, "_answers", lambda repo, service, folder: self.addresses[service])
        monkeypatch.setattr(platform, "run_pytest", self.run_pytest)
        monkeypatch.setattr(platform, "inside", self._inside)

    def _bring(self, repo):
        self.at = repo.root.name

    def run_pytest(self, service, out, tests, root, *options, env=None):
        self.asked.append((self.at, service, [test.removeprefix("/mnt/shop/") for test in tests]))
        return ""

    def _inside(self, service, *command, **_options):
        text = " ".join(command)
        if "tests.json" in text:
            wanted = self.asked[-1][2] if self.asked else []
            failed = [
                {
                    "test": name,
                    "file": name.split("::")[0],
                    "line": 3,
                    "message": message,
                }
                for name, message in self.failing[self.at].items()
                if any(name.startswith(one) for one in wanted)
            ]
            return json.dumps({"passed": 5, "failed": failed})
        if "queries-" in text:
            return json.dumps(self.queries[self.at]) if service == "lms" else ""
        return json.dumps(self.times) if "speed.json" in text and self.times else ""


@pytest.fixture
def fake(monkeypatch):
    """See ``FakePlatform``."""
    return FakePlatform(monkeypatch)


def _run(name, versions):
    return run_check(name, versions.head, versions.base)


def _query(line, count, first=1, last=9):
    return {
        "file": "shop/views.py",
        "line": line,
        "function": "orders",
        "count": count,
        "query": 'SELECT * FROM "shop_order"',
        "table": "shop_order",
        "places": [["shop/views.py", first, last]],
        "test": "shop/tests/test_a.py::test_new",
    }


def test_only_tests_the_pull_request_breaks_reject_it(versions, fake, capsys):
    versions.before(shop__tests__test_a_dot_py="old = 1\n", _dot_github__checks_dot_yml=SETTINGS)
    versions.after(
        shop__tests__test_a_dot_py="new = 1\n",
        shop__tests__test_studio_dot_py="x = 1\n",
    )
    broken = {
        "shop/tests/test_a.py::test_old": "wrong",
        "shop/tests/test_a.py::test_new": "wrong",
    }
    fake.failing = {"head": broken, "base": {"shop/tests/test_a.py::test_old": "wrong"}}
    result = _run("tests", versions)
    assert [found.key for found in result.new] == ["shop/tests/test_a.py::test_new"]
    assert [found.key for found in result.old] == ["shop/tests/test_a.py::test_old"]
    assert result.rejects
    # Everything once, then only what failed: on the version before, and what is new once more on this one.
    assert fake.asked[:2] == [
        ("head", "lms", ["shop/tests/test_a.py"]),
        ("head", "cms", ["shop/tests/test_studio.py"]),
    ]
    assert fake.asked[2] == ("base", "lms", sorted(broken))
    assert fake.asked[3] == ("head", "lms", ["shop/tests/test_a.py::test_new"])


def test_a_test_that_fails_only_once_does_not_reject(versions, fake, capsys, monkeypatch):
    versions.before(shop__tests__test_a_dot_py="old = 1\n")
    versions.after(shop__tests__test_a_dot_py="new = 1\n")
    answers = [{"shop/tests/test_a.py::test_x": "wrong"}, {}, {}]
    ask = fake.run_pytest

    def sometimes(*arguments, **options):
        fake.failing = {"head": answers[0], "base": {}}
        answers.append(answers.pop(0))
        return ask(*arguments, **options)

    monkeypatch.setattr(platform, "run_pytest", sometimes)
    assert not _run("tests", versions).new
    assert "failed once and passed" in capsys.readouterr().out


def test_tests_of_a_missing_package_are_left_out(versions, fake, capsys):
    versions.before(
        shop__tests__test_a_dot_py="x = 1\n",
        shop__tests__test_other_dot_py="x = 1\n",
        _dot_github__checks_dot_yml=SETTINGS,
    )
    versions.after(shop__tests__test_a_dot_py="y = 1\n")
    _run("tests", versions)
    assert fake.asked == [("head", "lms", ["shop/tests/test_a.py"])]
    assert "1 files are left out" in capsys.readouterr().out


def test_repeated_queries_count_only_in_functions_the_pull_request_changes(versions, fake):
    before = "".join(f"line_{number} = 1\n" for number in range(1, 30))
    versions.before(shop__views_dot_py=before, shop__tests__test_a_dot_py="x = 1\n")
    versions.after(shop__views_dot_py=before.replace("line_4 = 1", "line_4 = 2"))
    fake.queries = {
        "head": [_query(4, 9), {**_query(20, 9, 18, 25), "function": "bills"}],
        "base": [],
    }
    fake.queries["base"] = [
        _query(4, 5),
        {**_query(20, 5, 18, 25), "function": "bills"},
    ]
    result = _run("repeated-queries", versions)
    assert [found.line for found in result.new] == [4]
    assert [found.line for found in result.old] == [20]


def test_a_reason_on_the_line_allows_a_repeated_query(versions, fake):
    versions.before(shop__views_dot_py="x = 1\n", shop__tests__test_a_dot_py="x = 1\n")
    versions.after(shop__views_dot_py="x = 1  # repeated-query: three rows at most\n")
    fake.queries["head"] = [_query(1, 9)]
    assert not _run("repeated-queries", versions).new


def test_a_module_is_broken_when_no_service_can_load_it(versions, fake, capsys):
    versions.before(shop__a_dot_py="x = 1\n", _dot_github__checks_dot_yml="checks: {loads: all}\n")
    versions.after(shop__a_dot_py="y = 1\n")

    def fails(file):
        return {
            "file": file,
            "line": 2,
            "rule": "module-does-not-load",
            "message": "No module named 'nowhere'",
        }

    late = {"file": "shop/c.py", "line": 8, "message": "gone.py cannot be imported"}
    fake.scripts = {
        "lms": {
            "loaded": ["shop/b.py", "shop/c.py"],
            "problems": [fails("shop/a.py"), fails("shop/d.py")],
            "late": [late],
            "left_out": ["shop/needs_more.py"],
        },
        "cms": {
            "loaded": ["shop/d.py", "shop/c.py"],
            "problems": [fails("shop/a.py"), fails("shop/b.py")],
            "late": [late],
            "left_out": ["shop/needs_more.py"],
        },
    }
    result = _run("loads", versions)
    assert [(found.file, found.rule) for found in result.old] == [
        ("shop/a.py", "module-does-not-load"),
        ("shop/c.py", "import-leads-nowhere"),
    ]
    assert "1 files are left out" in capsys.readouterr().out


def _address(route, **answers):
    answers = {who.replace("_", " "): {"why": "", "open": False, "code": 403, **said} for who, said in answers.items()}
    names = {
        "other": "administrator of another site",
        "own": "administrator of the site",
    }
    answers = {names.get(who, who): said for who, said in answers.items()}
    return {
        "route": route,
        "file": "shop/views.py",
        "line": 7,
        "unknown": [],
        "answers": {"GET": answers},
    }


def test_open_addresses(versions, fake):
    versions.before(
        shop__views_dot_py="x = 1\n",
        tests__access__people_dot_py="x = 1\n",
        tests__access__open_dot_yml=OPEN,
        _dot_github__checks_dot_yml=SETTINGS,
    )
    fake.addresses["lms"] = [
        _address("shop/prices/", visitor={"open": True}, learner={"open": True}),
        _address("shop/orders/", visitor={"open": True}, learner={"open": True}),
        _address("shop/bills/", visitor={}, learner={"open": True}),
        _address("shop/order/<int:pk>/", visitor={}, learner={}, other={"open": True}),
        _address("shop/broken/", visitor={}, learner={}, own={"why": "KeyError: 'a'"}),
        _address(
            "shop/ask/",
            visitor={},
            learner={},
            own={"why": "ModuleNotFoundError: No module named 'other_package'"},
        ),
        {
            **_address("shop/file/<int:file>/", visitor={}, learner={}),
            "unknown": ["file"],
        },
    ]
    result = run_check("access", versions.head)
    assert [(found.rule, found.message.split("/shop/")[1].split("/")[0]) for found in result.new] == [
        ("open-to-every-account", "bills"),
        ("open-to-other-sites", "order"),
        ("address-crashes", "broken"),
        ("address-without-example", "file"),
    ]
    assert [found.rule for found in result.old] == ["open-to-everyone"]
    assert result.rejects


def test_the_list_of_open_addresses_stays_short(versions, fake):
    versions.before(tests__access__people_dot_py="x = 1\n", tests__access__open_dot_yml=OPEN)
    fake.addresses["lms"] = [_address("shop/prices/", visitor={}, learner={})]
    result = run_check("access", versions.head)
    assert [(found.rule, found.line) for found in result.new] == [
        ("list-out-of-date", 3),
        ("list-out-of-date", 5),
    ]


def test_a_package_must_say_who_calls_its_addresses(versions, fake):
    versions.before(shop__views_dot_py="x = 1\n")
    result = run_check("access", versions.head)
    assert result.rejects
    assert "people.py is missing" in result.error


def test_a_migration_that_stops_on_a_new_site(versions, fake):
    versions.before(_dot_github__checks_dot_yml=WEEKLY)

    def stopped(migration, *place):
        return {
            "migration": migration,
            "error": "ProgrammingError: no such table",
            "place": place,
        }

    fake.scripts = {
        "lms": [stopped("shop.0002_prices", "shop/models.py", 4, "save")],
        "cms": [stopped("auth.0001_initial", "shop/signals.py", 9, "greet")],
    }
    result = run_check("new-site", versions.head)
    assert [(found.file, found.line) for found in result.old] == [("shop/models.py", 4)]
    assert [(found.file, found.line) for found in result.new] == [("shop/signals.py", 9)]
    assert "auth.0001_initial stops on a new site" in result.new[0].message


def test_slow_addresses(versions, fake, capsys):
    versions.before(tests__access__volume_dot_py="x = 1\n", _dot_github__checks_dot_yml=WEEKLY)

    def took(route, seconds, queries):
        return {
            "route": route,
            "file": "shop/views.py",
            "line": 7,
            "seconds": seconds,
            "queries": queries,
        }

    fake.times = [
        took("shop/", 1.9, 20),
        took("shop/report/$", 9, 9000),
        took("shop/bills/", 2.1, 9),
        took("shop/a/", 1, 201),
    ]
    result = run_check("speed", versions.head)
    assert [found.message.split()[1] for found in result.old] == ["/shop/report/"]
    assert [found.message.split()[1] for found in result.new] == [
        "/shop/bills/",
        "/shop/a/",
    ]
    assert "9,000 or more queries" in result.old[0].message
    assert "4 addresses, the slowest first:\n   9.00 s   9000 queries  /shop/report/" in capsys.readouterr().out


def test_the_speed_needs_the_database_of_a_new_site(versions, fake):
    versions.before(tests__access__volume_dot_py="x = 1\n")
    assert "Did the check new-site run first?" in run_check("speed", versions.head).error
