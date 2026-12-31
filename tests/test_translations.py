"""The check for translations, with catalogs of one text."""

import json

import pytest

from checks.__main__ import run_check
from checks.translations import LANGUAGES, texts_of_script

HEAD = 'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8"\n\n'


def catalogs(folder, domain="django", **texts):
    """Write the same translations for every language."""
    entries = "".join(f'msgid "{text}"\nmsgstr "{translation}"\n\n' for text, translation in texts.items())
    for language in LANGUAGES:
        file = folder / language / "LC_MESSAGES" / f"{domain}.po"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(HEAD + entries, encoding="utf-8")


def found(versions):
    """What the check says about the version with the pull request."""
    versions.before()
    return [(one.rule, one.file, one.line, one.message) for one in run_check("translations", versions.head).new]


def settings(text):
    """The settings of the check."""
    return "checks: {translations: all}\nsettings:\n  translations:\n" + text


def test_a_text_without_translation_and_one_that_does_not_fit(versions):
    catalogs(versions.head / "locale", **{"Hello %(name)s": "Hola", "Sign in": "Entrar"})
    versions.after(
        _dot_github__checks_dot_yml=settings("    gettext: [{catalogs: locale}]\n"),
        views_dot_py='TITLE = _("Sign in")\nTEXT = _("Sign out")\n',
        page_dot_html="<p>\n${_('Good bye')}</p>\n",
    )
    rows = found(versions)
    missing = [row[1:3] for row in rows if row[0] == "text-without-translation"]
    assert missing == [("page.html", 2), ("views.py", 2)]
    unfit = [row[3] for row in rows if row[0] == "translation-does-not-fit"]
    assert len(unfit) == len(LANGUAGES)
    assert "has other placeholders: %(name)s became none" in unfit[0]


def test_catalogs_of_two_other_repositories(versions, tmp_path, monkeypatch):
    catalogs(tmp_path / "hub" / "locale", Welcome="Bienvenido", Broken="Roto {name}")
    catalogs(tmp_path / "platform", Email="Correo")
    monkeypatch.setenv("HUB", str(tmp_path / "hub"))
    monkeypatch.setenv("ELSEWHERE", str(tmp_path / "platform"))
    part = "    gettext: [{catalogs: [$HUB/locale, $ELSEWHERE], repository: hub}]\n"
    versions.after(
        _dot_github__checks_dot_yml=settings(part), page_dot_html="${_('Welcome')} ${_('Email')}\n${_('Nowhere')}\n"
    )
    versions.before()
    new = run_check("translations", versions.head).new
    assert [(one.file, one.line) for one in new] == [("page.html", 2)]
    assert new[0].fix == "Add the translation to locale of hub, and merge that first."


def test_the_texts_of_scripts(versions):
    catalogs(versions.head / "locale", domain="djangojs", Save="Guardar")
    versions.after(
        _dot_github__checks_dot_yml=settings("    gettext: [{catalogs: locale, domain: djangojs}]\n"),
        a_dot_js="const a = /[\"]/;\nshow(gettext(\"Save\"), gettext('It\\'s gone'));\n",
        page_dot_html="<p>${ngettext('{n} page', '{n} pages', n)}</p>\n<script>\nshow(gettext('Closed'));\n</script>\n",
    )
    assert [row[1:3] for row in found(versions)] == [("a.js", 2), ("page.html", 3)]


@pytest.mark.parametrize(
    "script, texts",
    [
        ("ngettext('{n} page', '{n} pages', n)", [(1, None, "{n} page")]),
        ('pgettext("date", "From")', [(1, "date", "From")]),
        ("gettext(name)", []),
        ("mygettext('no')", []),
    ],
)
def test_calls_in_a_script(tmp_path, script, texts):
    file = tmp_path / "a.js"
    file.write_text(script, encoding="utf-8")
    assert list(texts_of_script(file)) == texts


def test_messages_of_react(versions):
    folder = versions.head / "messages"
    folder.mkdir()
    for language in LANGUAGES:
        (folder / f"{language}.json").write_text(json.dumps({"a.title": "Hola {who}"}), encoding="utf-8")
    source = """import { defineMessages } from '@edx/frontend-platform/i18n';
export default defineMessages({
  title: { id: 'a.title', defaultMessage: 'Hello {name}', description: 'x' },
  end: { id: 'a.end', defaultMessage: 'Bye', description: 'x' },
});
"""
    versions.after(
        _dot_github__checks_dot_yml=settings("    messages: [{folders: [messages]}]\n"), src__messages_dot_js=source
    )
    rows = found(versions)
    assert ("text-without-translation", "src/messages.js", 4) in [row[:3] for row in rows]
    assert any("has other values: name became who" in row[3] for row in rows)
