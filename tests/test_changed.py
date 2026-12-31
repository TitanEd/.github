"""The checks of the change itself, and of the translations."""

import json

import pytest

from checks.__main__ import run_check
from checks.translations import message_misfits, misfit

HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'


def _catalogs(text, **changed):
    entry = 'msgid "{}"\nmsgstr "{}"\n'
    files = {}
    for language in ("hi", "ar", "es_419"):
        name = f"app__locale__{language}__LC_MESSAGES__django_dot_po"
        files[name] = HEADER + entry.format(text, changed.get(language, text))
    return files


SETTINGS = {"_dot_github__checks_dot_yml": "settings: {translations: {gettext: [{catalogs: app/locale}]}}"}


def test_new_lines_need_a_test(versions):
    lines = [f"a{number} = {number}" for number in range(20)]
    versions.before(app__a_dot_py="old = 1\n")
    versions.after(app__a_dot_py="old = 1\n" + "\n".join(lines) + "\n")
    report = {"files": {"app/a.py": {"executed_lines": [1, *range(2, 12)], "missing_lines": [*range(12, 22)]}}}
    (versions.head / "coverage.json").write_text(json.dumps(report))
    [found] = run_check("coverage", versions.head, versions.base).new
    assert "lines 12-21." in found.message
    assert "50 %" in found.message


def test_a_few_lines_without_a_test_are_fine(versions):
    versions.before(app__a_dot_py="old = 1\n")
    versions.after(app__a_dot_py="old = 1\nnew = 2\n")
    report = {"files": {"app/a.py": {"executed_lines": [], "missing_lines": [1, 2]}}}
    (versions.head / "coverage.json").write_text(json.dumps(report))
    assert not run_check("coverage", versions.head, versions.base).new


def test_without_a_report_the_check_fails(versions):
    versions.before(a_dot_py="old = 1\n")
    assert run_check("coverage", versions.head, versions.base).error


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"app__migrations__0001_initial_dot_py": "a = 2\n"}, "migration-changed"),
        ({"remove": ["app/migrations/0001_initial.py"]}, "migration-deleted"),
        ({"app__migrations__0001_initial_dot_py": "a = 1  # a remark\n"}, None),
        ({"app__migrations__0002_new_dot_py": "a = 2\n"}, None),
    ],
)
def test_migrations_in_use_stay_as_they_are(versions, change, rule):
    versions.before(app__migrations__0001_initial_dot_py="a = 1\n")
    versions.after(**change)
    found = run_check("old-migrations", versions.head, versions.base).new
    assert [problem.rule for problem in found] == ([rule] if rule else [])


def test_a_new_text_needs_its_translations(versions):
    versions.before(**SETTINGS, **_catalogs("Old"), app__a_dot_py="_('Old')\n")
    versions.after(app__a_dot_py="_('Old')\n_('New')\n", app__a_dot_html="{% trans 'Also new' %}")
    found = run_check("translations", versions.head, versions.base).new
    assert {(problem.file, problem.line) for problem in found} == {("app/a.py", 2), ("app/a.html", 1)}
    assert "Hindi, Arabic, Spanish" in found[0].message


def test_a_translated_text_is_fine(versions):
    versions.before(**SETTINGS, **_catalogs("Old"))
    versions.after(app__a_dot_py="_('New')\n", app__b_dot_html="<%page/>${_('New')}", **_catalogs("New"))
    assert not run_check("translations", versions.head, versions.base).new


def test_a_translation_with_another_placeholder(versions):
    versions.before(**SETTINGS, **_catalogs("{count} lessons"))
    versions.after(**_catalogs("{count} lessons", hi="{number} lessons"))
    [found] = run_check("translations", versions.head, versions.base).new
    assert "Hindi" in found.message


@pytest.mark.parametrize(
    ("text", "translation", "wrong"),
    [
        ("%(n)s of %(m)s", "%(m)s: %(n)s", ""),
        ("%(n)s of %(m)s", "%(m)s", "placeholders"),
        ("<a href='{url}'>Go</a>", "<a href='{url}'>Ve</a>", ""),
        ("<b>Go</b>", "Ve", "tags"),
        ("Go", "Ve https://example.com/x", "example.com"),
        ("Read https://example.com/x", "Lea https://example.com/x", ""),
        ("Such as https://example.com/x, or", "مثل https://example.com/x، أو", ""),
        ("Name: ", "Nombre:", "space at its end"),
        ("Name", "Nombre ", ""),
        ("100% sure", "100% seguro", ""),
    ],
)
def test_translations_fit_their_text(text, translation, wrong):
    found = misfit(text, translation)
    assert wrong in found if wrong else not found


def test_a_plural_form_may_leave_the_number_out():
    assert not misfit("{count} lessons", "one lesson", plural=True)
    assert misfit("{count} lessons", "{number} lessons", plural=True)


@pytest.mark.parametrize(
    ("text", "translation", "wrong"),
    [
        ("{n, plural, one {# lesson} other {# lessons}}", "{n, plural, one {# पाठ} other {# पाठ}}", ""),
        ("{n, plural, one {a} other {b}}", "{n, plural, one {a}}", "cannot be read"),
        ("Hello {name}", "Hola {nombre}", "values"),
        ("<b>Hello</b>", "Hola", "tags"),
        ("Hello", "Hola <a>https://example.com</a>", "tags"),
    ],
)
def test_messages_of_react_apps_fit_their_text(text, translation, wrong):
    [found] = message_misfits([(text, translation)])
    assert wrong in found if wrong else not found


def test_a_new_message_of_a_react_app_needs_its_translations(versions):
    settings = "settings: {translations: {messages: [{folders: [i18n], only: ['src/**']}]}}"
    languages = {f"i18n__{name}_dot_json": '{"a": "A"}' for name in ("hi", "ar", "es_dash_419")}
    versions.before(_dot_github__checks_dot_yml=settings, **languages)
    source = (
        "const m = defineMessages({\n  a: {id: 'a', defaultMessage: 'A'},\n  b: {id: 'b', defaultMessage: 'B ' + 'b'},\n});\n"
        'const C = () => <FormattedMessage id="c" defaultMessage="C" />;\n'
    )
    versions.after(src__a_dot_jsx=source, src__a_dot_test_dot_jsx=source)
    found = run_check("translations", versions.head, versions.base).new
    assert [(problem.line, problem.key) for problem in found] == [(3, "B b"), (5, "C")]
