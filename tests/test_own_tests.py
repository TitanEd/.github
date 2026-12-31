"""Tests of a repository that need no Open edX: they really run here."""

import json
import sys

import pytest

from checks import own_tests
from checks.__main__ import run_check

SETTINGS = {
    "_dot_github__checks_dot_yml": "settings: {tests: {here: backend, only: ['backend/tests/**']}, coverage: {of: []}}"
}
BROKEN = "def test_old():\n    assert 1 == 2\n"


@pytest.fixture(autouse=True)
def _here(monkeypatch, tmp_path):
    monkeypatch.setattr(own_tests, "OUT", str(tmp_path / "out"))
    monkeypatch.setenv("TESTS_HOME", sys.prefix)


def _covered(tmp_path, ran, missed):
    folder = tmp_path / "out" / "all-here"
    folder.mkdir(parents=True)
    report = {"files": {"app/a.py": {"executed_lines": ran, "missing_lines": missed}}}
    (folder / "coverage.json").write_text(json.dumps(report))


def test_a_failing_test_is_named_with_its_line(versions, capsys):
    versions.before(**SETTINGS, backend__tests__test_a_dot_py=BROKEN, orbit__tests_b_dot_py="1 / 0\n")
    versions.after(
        backend__shop_dot_py="def price():\n    return 3\n",
        backend__tests__test_b_dot_py="from shop import price\n\n\ndef test_price():\n    assert price() == 4\n",
    )
    result = run_check("tests", versions.head, versions.base)
    assert [(found.file, found.line, found.key) for found in result.new] == [
        ("backend/tests/test_b.py", 5, "backend/tests/test_b.py::test_price")
    ]
    assert [found.key for found in result.old] == ["backend/tests/test_a.py::test_old"]
    assert "0 tests passed, 2 failed" in capsys.readouterr().out
    assert not run_check("repeated-queries", versions.head, versions.base).error


def test_the_environment_must_be_named(versions, monkeypatch):
    monkeypatch.delenv("TESTS_HOME")
    versions.before(**SETTINGS, backend__tests__test_a_dot_py=BROKEN)
    assert "TESTS_HOME" in run_check("tests", versions.head, versions.base).error


def test_new_lines_need_a_test(versions, tmp_path):
    lines = [f"a{number} = {number}" for number in range(20)]
    versions.before(**SETTINGS, backend__app__a_dot_py="old = 1\n")
    versions.after(backend__app__a_dot_py="old = 1\n" + "\n".join(lines) + "\n")
    _covered(tmp_path, [1, *range(2, 12)], [*range(12, 22)])
    [found] = run_check("coverage", versions.head, versions.base).new
    assert found.file == "backend/app/a.py"
    assert "lines 12-21." in found.message
    assert "50 %" in found.message


def test_a_few_lines_without_a_test_are_fine(versions, tmp_path):
    versions.before(**SETTINGS, backend__app__a_dot_py="old = 1\n")
    versions.after(backend__app__a_dot_py="old = 1\nnew = 2\n")
    _covered(tmp_path, [], [1, 2])
    assert not run_check("coverage", versions.head, versions.base).new


def test_without_the_tests_there_is_nothing_to_read(versions):
    versions.before(**SETTINGS, backend__app__a_dot_py="old = 1\n")
    assert "has to run first" in run_check("coverage", versions.head, versions.base).error
    assert "has to run first" in run_check("repeated-queries", versions.head, versions.base).error
