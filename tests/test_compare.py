"""A pull request answers for the problems it adds, and only for those."""

import pytest

from checks.__main__ import main, run_check
from checks.core import Changes, CheckError, Problem, Settings, compare, fits

BAD_LINE = "print(missing)\n"


def test_old_problem_is_old_even_when_its_line_moves(versions):
    versions.before(app_dot_py=f'"""App."""\n{BAD_LINE}')
    versions.after(app_dot_py=f'"""App."""\n\nvalue = 1\n\n{BAD_LINE}')
    result = run_check("names", versions.head, versions.base)
    assert not result.new
    assert [found.line for found in result.old] == [5]
    assert not result.rejects


def test_new_problem_rejects(versions):
    versions.before(app_dot_py='"""App."""\n')
    versions.after(app_dot_py=f'"""App."""\n{BAD_LINE}')
    result = run_check("names", versions.head, versions.base)
    assert [(found.file, found.line, found.rule) for found in result.new] == [("app.py", 2, "F821")]
    assert result.rejects


def test_a_second_equal_problem_is_new(versions):
    versions.before(app_dot_py=f'"""App."""\n{BAD_LINE}')
    versions.after(app_dot_py=f'"""App."""\n{BAD_LINE}value = 1\n{BAD_LINE}')
    result = run_check("names", versions.head, versions.base)
    assert [found.line for found in result.new] == [4]
    assert [found.line for found in result.old] == [2]


def test_a_renamed_file_keeps_its_old_problems(versions):
    text = '"""App."""\n' + "".join(f"value_{number} = {number}\n" for number in range(20)) + BAD_LINE
    versions.before(old_dot_py=text)
    versions.after(remove=["old.py"], new_dot_py=text)
    result = run_check("names", versions.head, versions.base)
    assert not result.new
    assert [found.file for found in result.old] == ["new.py"]


def test_a_problem_that_grows_is_new():
    small, big = (Problem("a.py", 1, "too-many-branches", "x", key="f", size=size) for size in (12, 15))
    changes = Changes()
    changes.files = {"a.py": "a.py"}
    assert compare([big], [small], changes) == ([big], [])
    assert compare([small], [big], changes) == ([], [small])


def test_equal_names_of_different_size_are_not_mixed_up():
    small, big = (Problem("a.py", line, "too-many-branches", "x", key="f", size=line) for line in (12, 15))
    changes = Changes()
    assert compare([small, big], [big, small], changes) == ([], [small, big])
    changes.files, changes.added["a.py"] = {"a.py": "a.py"}, {14}
    grown = Problem("a.py", 14, "too-many-branches", "x", key="f", size=14)
    assert compare([grown, big], [small, big], changes) == ([grown], [big])


@pytest.mark.parametrize(
    ("mode", "rejects"),
    [("all", True), ("new", False), ("report", False)],
)
def test_modes_for_old_problems(versions, mode, rejects):
    versions.before(app_dot_py=f'"""App."""\n{BAD_LINE}', _dot_github__checks_dot_yml=f"checks: {{names: {mode}}}\n")
    versions.after(other_dot_py='"""Other."""\n')
    assert run_check("names", versions.head, versions.base).rejects is rejects


def test_report_mode_never_rejects(versions):
    versions.before(app_dot_py='"""App."""\n', _dot_github__checks_dot_yml="checks: {names: report}\n")
    versions.after(app_dot_py=f'"""App."""\n{BAD_LINE}')
    result = run_check("names", versions.head, versions.base)
    assert result.new
    assert not result.rejects


def test_a_hint_never_rejects(versions):
    versions.before(app_dot_py='"""App."""\n', _dot_github__checks_dot_yml="checks: {queries: all}\n")
    versions.after(app_dot_py='"""App."""\nfor row in rows:\n    Course.objects.get(id=row)\n')
    result = run_check("queries", versions.head, versions.base)
    assert [found.rule for found in result.new] == ["query-in-a-loop"]
    assert not result.rejects


def test_without_a_version_before_nothing_is_new(versions):
    versions.before(app_dot_py=f'"""App."""\n{BAD_LINE}')
    result = run_check("names", versions.head)
    assert not result.new
    assert result.old
    assert not result.rejects


def test_a_check_that_cannot_run_rejects(versions):
    versions.before(app_dot_py='"""App."""\n', _dot_github__checks_dot_yml="checks: {names: sometimes}\n")
    result = run_check("names", versions.head)
    assert "sometimes" in result.error
    assert result.rejects


def test_exit_code_and_result_file(versions, tmp_path, capsys):
    versions.before(app_dot_py='"""App."""\n')
    versions.after(app_dot_py=f'"""App."""\n{BAD_LINE}')
    folders = ["--head", str(versions.head), "--base", str(versions.base), "--out", str(tmp_path / "out")]
    assert main(["syntax", *folders]) == 0
    assert main(["names", *folders]) == 1
    assert (tmp_path / "out" / "names.json").exists()
    assert "app.py:2" in capsys.readouterr().out


def test_own_check_of_a_repository(versions):
    own = (
        'from checks.core import Problem\nTITLE = "Our rule"\n\n\n'
        'def check(repo):\n    return [Problem(path, 1, "ours", "no") for path in repo.files("*.txt")]\n'
    )
    versions.before(_dot_github__checks__ours_dot_py=own, old_dot_txt="old")
    versions.after(new_dot_txt="new")
    result = run_check("ours", versions.head, versions.base)
    assert result.title == "Our rule"
    assert [found.file for found in result.new] == ["new.txt"]


def test_slow_check_of_a_repository_looks_for_what_it_found_only(versions, capsys):
    own = (
        'from checks.core import Problem\nTITLE = "Slow"\nSLOW = True\n\n\n'
        "def check(repo, suspects=None):\n"
        "    print('looked for', sorted(found.key for found in suspects or ()))\n"
        '    return [Problem(path, 1, "ours", "no", key=path) for path in repo.files("*.txt")]\n'
    )
    versions.before(_dot_github__checks__ours_dot_py=own, old_dot_txt="old")
    versions.after(new_dot_txt="new")
    result = run_check("ours", versions.head, versions.base)
    assert [found.file for found in result.new] == ["new.txt"]
    assert [found.file for found in result.old] == ["old.txt"]
    assert "looked for ['new.txt', 'old.txt']" in capsys.readouterr().out


def test_unknown_check(versions):
    versions.before(app_dot_py="")
    assert "no check 'nothing'" in run_check("nothing", versions.head).error


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("a/b/c.py", "*.py", True),
        ("a/b/c.py", "a/*.py", False),
        ("a/b/c.py", "a/**/*.py", True),
        ("a/c.py", "a/**/*.py", True),
        ("a/b/c.py", "**/b/**", True),
        ("a/b/c.pyc", "*.py", False),
    ],
)
def test_patterns(path, pattern, expected):
    assert fits(path, [pattern]) is expected


def test_settings_refuse_unknown_entries():
    with pytest.raises(CheckError):
        Settings({"check": {}})
