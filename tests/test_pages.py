"""The pages of a small website, opened in Chrome."""

import pytest

from checks import pages
from checks.__main__ import run_check

SETTINGS = """
server: python3 -m http.server 8973 --bind 127.0.0.1
address: http://127.0.0.1:8973
parts: section
pages:
  home: /index.html
  small: {path: /index.html, width: 390}
"""
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Home</title>
<style>body {{ color: #222; background: #fff }}</style></head>
<body><main><section id="top"><h1>Welcome</h1><p>Text</p></section>
<section id="more"><h2>More</h2>{more}</section></main></body></html>
"""
MISTAKES = {
    "script-error": "<script>document.nothing.here()</script>",
    "file-missing": '<script src="/not-there.js"></script>',
    "broken-picture": '<img src="data:image/png;base64,AAAA" alt="A cat" width="20" height="20">',
    "broken-link": '<a href="/gone.html">Read more</a>',
    "confidential-in-the-console": "<script>console.log('signed in as', 'someone@example.com')</script>",
    "accessibility-color-contrast": '<p style="color: #aaa">Pale</p>',
    "wider-than-the-window": '<div style="width: 700px">Wide</div>',
}


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "OUT", tmp_path / "pages")
    monkeypatch.setattr(pages, "REPORT", tmp_path / "pages" / "pictures.html")


@pytest.fixture
def website(versions):
    versions.before(
        index_dot_html=PAGE.format(more="<p>Fine</p>"), other_dot_html="", _dot_github__pages_dot_yml=SETTINGS
    )
    return versions


def test_what_goes_wrong_on_a_page(website):
    website.after(index_dot_html=PAGE.format(more="".join(MISTAKES.values())))
    new = run_check("pages", website.head, website.base).new
    assert {found.rule for found in new} == set(MISTAKES)
    assert [found.message for found in new if found.rule == "wider-than-the-window"] == [
        "small: the content does not fit into a window of 390 pixels (#more div)"
    ]
    assert "someone@example.com" not in str(new)
    assert {found.line for found in new if found.message.startswith("small")} == {7}
    pale = next(found.message for found in new if found.rule == "accessibility-color-contrast")
    assert pale.startswith("home, small: text #aaaaaa on #ffffff has a contrast of 2.32, it needs 4.5 (#more > p")


def test_an_old_mistake_does_not_reject(website):
    pale = MISTAKES["accessibility-color-contrast"]
    website.after(index_dot_html=PAGE.format(more=pale))
    assert run_check("pages", website.head, website.base).rejects
    assert not run_check("pages", website.head, website.head).rejects


def test_the_same_mistake_at_one_more_place_is_new(versions):
    pale = MISTAKES["accessibility-color-contrast"]
    versions.before(index_dot_html=PAGE.format(more=pale), _dot_github__pages_dot_yml=SETTINGS)
    versions.after(index_dot_html=PAGE.format(more=2 * pale))
    (found,) = run_check("pages", versions.head, versions.base).new
    assert found.message.endswith("and 1 more)")


def test_a_page_that_is_gone(website):
    website.after(remove=["index.html"])
    assert "page-broken" in {found.rule for found in run_check("pages", website.head, website.base).new}


def test_only_the_changed_part_is_shown(website):
    website.after(index_dot_html=PAGE.format(more="<p>Better</p>"))
    result = run_check("screenshots", website.head, website.base)
    assert [found.message for found in result.new] == [
        "home: 1 of 2 pictures changed: More.",
        "small: 1 of 2 pictures changed: More.",
    ]
    assert not result.rejects
    report = pages.REPORT.read_text()
    assert report.count("<section>") == 2
    assert "Welcome" not in report


def test_equal_pages_have_equal_pictures(website):
    website.after(other_dot_html="something else")
    assert not run_check("screenshots", website.head, website.base).new
    assert not pages.REPORT.exists()


def test_a_server_that_does_not_start(versions):
    versions.before(_dot_github__pages_dot_yml=SETTINGS.replace("python3 -m http.server 8973", "ls nothing"))
    assert "did not start" in run_check("pages", versions.head).error
