"""The pages of a small website, opened in Chrome."""

import pytest
from PIL import Image

from checks import pages
from checks.__main__ import run_check
from checks.serve import Site

SETTINGS = """
server: python3 -m http.server 8971 --bind 127.0.0.1
address: http://127.0.0.1:8971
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


def test_a_version_before_that_does_not_start(versions):
    """The first pull request that brings the test pages, or one that repairs them."""
    pale = PAGE.format(more=MISTAKES["accessibility-color-contrast"])
    settings = SETTINGS.replace("python3 -m http.server", "python3 server.py")
    server = "import runpy, sys\nrunpy.run_module('http.server', run_name='__main__')\n"
    versions.before(index_dot_html=pale, _dot_github__pages_dot_yml=settings)
    versions.after(server_dot_py=server)
    for name in ("pages", "screenshots"):
        result = run_check(name, versions.head, versions.base)
        assert not result.error and not result.rejects
        assert [found.rule for found in result.new] == ["nothing-to-compare"]
        assert bool(result.old) == (name == "pages")
    assert "did not start" in run_check("pages", versions.base).error


def test_the_same_mistake_at_one_more_place_is_new(versions):
    pale, unnamed = MISTAKES["accessibility-color-contrast"], '<input type="text">'
    versions.before(index_dot_html=PAGE.format(more=pale + unnamed), _dot_github__pages_dot_yml=SETTINGS)
    versions.after(index_dot_html=PAGE.format(more=2 * pale + 2 * unnamed), other_dot_html=PAGE.format(more=pale))
    (found,) = run_check("pages", versions.head, versions.base).new  # but the two pale colours are known
    assert found.rule == "accessibility-label"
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
    versions.before(_dot_github__pages_dot_yml=SETTINGS.replace("python3 -m http.server 8971", "ls nothing"))
    assert "did not start" in run_check("pages", versions.head).error


SITE = Site(
    address="http://abc.localhost:8971",
    cookies={"visitor": {}, "learner": {"sessionid": "one"}},
    values={"slug@blogs/": "first"},
    pages=[
        {"name": "/orders/", "path": "/orders/", "as": "learner", "why": ""},
        {"name": "/chat/", "path": "/chat/", "as": "learner", "why": "ModuleNotFoundError: No module named 'chat'"},
    ],
    missing=("chat",),
)


def test_who_opens_what():
    listed = {"blog": "/blogs/{slug@blogs/}/", "cart": {"path": "/cart/", "as": "learner", "cookies": {"a": "b"}}}
    settings = {"every": True, "looks": {"light": {}, "phone": {"width": 390}}, "pages": listed}
    views = {view["name"]: view for view in pages._views(settings, SITE)}
    assert list(views) == ["blog (light)", "blog (phone)", "cart (light)", "cart (phone)", "/orders/"]
    assert views["blog (phone)"]["address"] == "http://abc.localhost:8971/blogs/first/"
    assert views["blog (phone)"]["width"] == 390
    assert views["blog (light)"]["cookies"] == {}
    assert views["cart (light)"]["cookies"] == {"sessionid": "one", "a": "b"}
    assert [view["picture"] for view in views.values()] == [True, True, True, True, False]


def test_a_link_only_the_person_who_sees_it_can_open(monkeypatch):
    monkeypatch.setattr(pages, "status", lambda address, cookies=None: 200 if cookies or "open" in address else 404)
    seen = [
        {"name": "people", "links": ["http://a/open", "http://a/mine"]},
        {"name": "home", "links": ["http://a/open?more", "http://a/gone"]},
    ]
    asked = [{"name": "people", "cookies": {"sessionid": "one"}}, {"name": "home", "cookies": {}}]
    assert pages._broken(seen, asked) == {"http://a/gone": [404, "home"]}


def _picture(*rows):
    picture = Image.new("RGB", (100, 1000), "white")
    for row in rows:
        picture.paste("black", (0, row, 100, row + 10))
    return picture


def test_the_report_shows_the_changed_rows():
    before, after = pages._cut(_picture(500), _picture(520))
    assert (before.height, after.height) == (190, 190)  # from 80 above the first to 80 below the last
    longer = Image.new("RGB", (100, 1200), "white")
    before, after = pages._cut(_picture(500), longer)
    assert (before.height, after.height) == (580, 780)  # all that follows
