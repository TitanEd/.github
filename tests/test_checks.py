"""Every check finds its kind of mistake and leaves correct code alone."""

import subprocess

import pytest

from checks import libraries
from checks.__main__ import run_check
from checks.core import Repo, Settings

# Check, file, wrong text, rule that must find it, correct text.
CASES = [
    ("syntax", "a.py", "def f(:\n", "syntax", "def f():\n    pass\n"),
    ("syntax", "a.json", '{"a": 1,}', "syntax", '{"a": 1}'),
    ("syntax", "a.json", '{"a": 1, "a": 2}', "syntax", '{"a": 1, "b": 2}'),
    ("syntax", "tsconfig.json", '{"a": 1 "b": 2}', "syntax", '{\n  // why\n  "a": "http://b", /* c */\n}'),
    ("syntax", "a.yml", "a: 1\na: 2\n", "syntax", "a: 1\nb: !tag 2\n"),
    ("syntax", "a.toml", "a = \n", "syntax", "a = 1\n"),
    ("syntax", "a.svg", "<svg><g></svg>", "syntax", "<svg><g/></svg>"),
    ("syntax", "a.js", "const a = ;", "syntax", "const a = 1;"),
    ("syntax", "a.jsx", "const A = () => <p>;", "syntax", "const A = () => <p>a</p>;"),
    ("syntax", "a.css", "a { color: red; !important }", "syntax", "a { color: red !important; }"),
    ("syntax", "a.scss", "a { b { color: red; }", "syntax", "$x: 1px;\na { b { width: $x; } }"),
    ("syntax", "a.sh", "if true; then\n", "syntax", "if true; then echo a; fi\n"),
    ("syntax", "mako.html", "<%page/>\n% if a:\n<p></p>\n", "syntax", "<%page/>\n% if a:\n<p></p>\n% endif\n"),
    ("syntax", "mako.html", "<%page/>\n${a b}\n", "syntax", "<%page/>\n${a}\n"),
    ("syntax", "django.html", "{% if a %}<p></p>", "syntax", "{% if a %}<p></p>{% endif %}"),
    ("syntax", "a.md", "<<<<<<< HEAD\na\n=======\nb\n>>>>>>> other\n", "syntax", "a\n=======\n"),
    ("lint", "a.py", '"""A."""\nimport os\n', "F401", '"""A."""\n\nimport os\n\nprint_name = os.name\n'),
    ("lint", "a.py", '"""A."""\nx = {"a":1}\n', "format", '"""A."""\n\nx = {"a": 1}\n'),
    ("lint", "a.js", "console.log('a');", "no-console", "console.warn('a');"),
    ("lint", "a.js", "var a = { b: 1, b: 2 }; f(a);", "no-dupe-keys", "var a = { b: 1 }; window.f(a);"),
    ("lint", "a.css", "a { colr: red; }", "property-no-unknown", "a { color: red; }"),
    ("lint", "a.html", '<a href="b" href="c">a</a>', "duplicate-attribute", '<a href="${a}" ${b} ${c}>a</a>'),
    ("lint", "a.html", '<img src="a.png">', "picture-without-text", '<img src="a.png" alt="">'),
    ("lint", "a.sh", "#!/bin/bash\nrm $1\n", "SC2086", '#!/bin/bash\nrm "$1"\n'),
    ("names", "a.py", "print(missing)\n", "F821", "here = 1\nprint(here)\n"),
    ("names", "a.py", '"{a} {b}".format(a=1)\n', "F524", '"{a}".format(a=1)\n'),
    ("names", "a.js", "missing(1);", "no-undef", "document.write(1);"),
    ("security", "a.py", "eval(input())\n", "S307", "int(input())\n"),
    (
        "security",
        "a.py",
        "class A(APIView):\n    def get(self, request):\n        return 1\n",
        "view-without-access-rule",
        "class A(APIView):\n    permission_classes = [IsAdmin]\n\n    def get(self, request):\n        return 1\n",
    ),
    (
        "security",
        "a.py",
        "@api_view(['GET'])\ndef a(request):\n    return 1\n",
        "api-function-without-access-rule",
        "@api_view(['GET'])\n@permission_classes([IsAdmin])\ndef a(request):\n    return 1\n",
    ),
    (
        "security",
        "a.py",
        "@csrf_exempt\n@login_required\ndef a(request):\n    return 1\n",
        "form-protection-switched-off",
        "@login_required\ndef a(request):\n    return 1\n",
    ),
    (
        "security",
        "a.py",
        "def a(request):\n    return redirect(request.GET.get('next'))\n",
        "redirect-to-any-address",
        "def a(request):\n    return redirect(reverse('home'))\n",
    ),
    (
        "security",
        "a.py",
        "def a(request):\n    page = request.POST.get('next', '').strip() or '/'\n    return HttpResponseRedirect(page)\n",
        "redirect-to-any-address",
        "def a(request):\n    page = page_of(course=request.POST.get('course'))\n    return HttpResponseRedirect(page)\n",
    ),
    (
        "security",
        "a.py",
        "def a(request):\n    return redirect(f\"{request.GET['next']}?done=1\")\n",
        "redirect-to-any-address",
        "def a(request):\n    return redirect(f\"/courses/?q={request.GET['q']}\")\n",
    ),
    (
        "security",
        "a.py",
        "def a(request):\n    return requests.get(request.GET['url'], timeout=5)\n",
        "outside-call-with-address-of-the-request",
        "def a(request):\n    return requests.get('https://example.com', timeout=5)\n",
    ),
    (
        "security",
        "a.py",
        "def a(name):\n    return mark_safe(f'<b>{name}</b>')\n",
        "text-marked-as-safe",
        "def a(name):\n    return format_html('<b>{}</b>', name)\n",
    ),
    (
        "security",
        "a.py",
        "def a(cursor, name):\n    cursor.execute(f\"SELECT * FROM a WHERE b = '{name}'\")\n",
        "S608",
        'def a(cursor, name):\n    cursor.execute("SELECT * FROM a WHERE b = %s", [name])\n',
    ),
    (
        "security",
        "a.py",
        "def a(password):\n    log.info('signed in %s', password)\n",
        "secret-in-the-log",
        "def a(password):\n    log.info('signed in')\n",
    ),
    (
        "security",
        "a.py",
        (
            "def a():\n    try:\n        f()\n    except ValueError as error:\n"
            "        return JsonResponse({'message': str(error)}, status=500)\n"
        ),
        "error-text-shown-to-people",
        "def a():\n    try:\n        f()\n    except ValueError:\n        return JsonResponse({'message': 'no'}, status=500)\n",
    ),
    ("security", "a.js", "a.innerHTML = `<b>${name}</b>`;", "html-from-values", "a.textContent = name;"),
    ("security", "a.js", "a.postMessage(b, '*');", "message-to-any-window", "a.postMessage(b, origin);"),
    (
        "security",
        "a.js",
        "console.warn('signed in', user.email);",
        "confidential-value-in-the-console",
        "console.warn('not signed in');",
    ),
    ("queries", "a.py", "n = len(Course.objects.filter(a=1))\n", "all-rows-to-count-them", "n = f.count()\n"),
    (
        "queries",
        "a.html",
        "<%page/>\n% for a in User.objects.all():\n% endfor\n",
        "query-in-a-template",
        "<%page/>\n## User.objects.all()\n% for a in users:\n% endfor\n",
    ),
    (
        "texts",
        "a.py",
        "def a(request):\n    messages.success(request, 'It is saved')\n",
        "text-without-translation",
        "def a(request):\n    messages.success(request, _('It is saved'))\n",
    ),
    (
        "texts",
        "a.py",
        "def a(name):\n    return _(f'Hello {name}')\n",
        "INT001",
        "def a(name):\n    return _('Hello')\n",
    ),
    (
        "texts",
        "a.html",
        "<p>\n\nPlease sign in</p>",
        "text-without-translation",
        "<p>{% blocktrans %}Please sign in{% endblocktrans %}</p><p>{% trans 'Please sign in' %}</p>",
    ),
    ("links", "a.html", "{% static 'js/no.js' %}", "missing-file", "{% static 'js/yes.js' %}"),
    ("links", "a.html", '<%include file="no.html"/>', "missing-file", '<%include file="yes.html"/>'),
    ("links", "a.css", "a { background: url(no.png); }", "missing-file", "a { background: url(data:image/png,a); }"),
    ("pictures", "a.png", "not a picture", "broken-picture", None),
]


@pytest.fixture(autouse=True)
def _platform(tmp_path, monkeypatch):
    """A platform without any file, for the checks that compare with it."""
    folder = tmp_path / "platform"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    monkeypatch.setenv("PLATFORM", str(folder))


def _files(name, text):
    return {name.replace(".", "_dot_"): text}


@pytest.mark.parametrize(("check", "name", "wrong", "rule", "correct"), CASES)
def test_check(versions, check, name, wrong, rule, correct):
    versions.before(lms__static__js__yes_dot_js="", lms__templates__yes_dot_html="")
    versions.after(**_files(name, wrong))
    result = run_check(check, versions.head, versions.base)
    assert not result.error
    assert rule in {found.rule for found in result.new}
    assert result.rejects
    if correct is not None:
        versions.after(**_files(name, correct))
        result = run_check(check, versions.head, versions.base)
        assert not result.new, result.new


def test_the_line_of_a_text_is_the_line_it_starts_on(versions):
    versions.before(a_dot_html="")
    versions.after(a_dot_html="<div>\n  <p>\n    Please sign in\n  </p>\n</div>\n")
    assert [found.line for found in run_check("texts", versions.head, versions.base).new] == [3]


def test_too_complex_function(versions):
    body = "".join(f"    if a == {number}:\n        return {number}\n" for number in range(12))
    versions.before(a_dot_py="")
    versions.after(a_dot_py=f"def f(a):\n{body}    return a\n")
    assert [found.rule for found in run_check("clean", versions.head, versions.base).new] == ["too-many-branches"]


def test_copied_block(versions):
    block = "".join(f"value_{number} = compute({number})\n" for number in range(12))
    versions.before(a_dot_py=block)
    versions.after(b_dot_py=f"start = 1\n{block}")
    new = run_check("clean", versions.head, versions.base).new
    assert ("b.py", 2, "copied-block") in {(found.file, found.line, found.rule) for found in new}


def test_a_removed_file_is_missed_in_files_nobody_changed(versions):
    versions.before(lms__static__js__a_dot_js="", page_dot_html="{% static 'js/a.js' %}")
    versions.after(remove=["lms/static/js/a.js"])
    assert [found.file for found in run_check("links", versions.head, versions.base).new] == ["page.html"]


def test_secret_in_an_earlier_commit_of_the_pull_request(versions):
    key = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
    versions.before(a_dot_py="")
    versions.after(b_dot_py=f'KEY = "{key}"\n')
    now = run_check("secrets", versions.head, versions.base)
    assert [found.file for found in now.new] == ["b.py"]
    assert key not in str(now)
    versions.after(b_dot_py="KEY = None\n")
    assert not run_check("secrets", versions.head, versions.base).new
    later = run_check("secrets", versions.head, versions.base, commits="--max-count=2 HEAD")
    assert [found.file for found in later.new] == ["b.py"]


def test_a_value_marked_as_harmless_is_harmless_in_earlier_commits_too(versions):
    key = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
    versions.before(a_dot_py="")
    versions.after(b_dot_py=f'KEY = "{key}"\n')
    versions.after(b_dot_py=f'KEY = "{key}"  # gitleaks:allow - made up\n')
    assert not run_check("secrets", versions.head, versions.base, commits="--max-count=2 HEAD").new


def test_files_we_did_not_write_are_left_alone(versions):
    versions.before(_dot_github__checks_dot_yml="not_ours: ['vendor/**']\n")
    versions.after(vendor__a_dot_js="missing(1);")
    assert not run_check("names", versions.head, versions.base).new


def test_a_repository_can_add_rules_for_style_sheets(versions):
    rule = "{color-no-hex: [true, {message: 'Use a token.'}]}"
    versions.before(_dot_github__checks_dot_yml=f"settings:\n  lint:\n    styles: {rule}\n")
    versions.after(a_dot_scss="a {\n  color: #fff;\n}\n")
    (found,) = run_check("lint", versions.head, versions.base).new
    assert (found.rule, found.message) == ("color-no-hex", "Use a token.")


def test_the_list_of_copied_libraries_must_tell_the_truth(versions):
    listed = (
        "- {name: jquery, version: 3.6.0, path: js/jquery.js}\n- {name: swiper, version: 5.3.7, path: js/swiper.js}\n"
    )
    versions.before(js__jquery_dot_js="/* jQuery v3.7.1 */\n", _dot_github__bundled_dash_libraries_dot_yml=listed)
    found = list(libraries.copied(Repo(versions.head, Settings())))
    assert [problem.message for problem in found] == [
        "jquery: js/jquery.js is not version 3.6.0.",
        "swiper: js/swiper.js does not exist.",
    ]


def test_a_library_that_is_only_listed_now_was_there_before(versions):
    versions.before(js__jquery_dot_js="/* jQuery v3.6.0 */\n")
    names = {"jquery": "js/jquery.js", "swiper": "js/swiper.js"}
    listed = "".join(f"- {{name: {name}, version: 3.6.0, path: {path}}}\n" for name, path in names.items())
    versions.after(js__swiper_dot_js="// swiper 3.6.0\n", _dot_github__bundled_dash_libraries_dot_yml=listed)
    before = Repo(versions.base, Settings.read(versions.head))
    assert [entry["name"] for entry in libraries.copied_ones(before)] == ["jquery"]


@pytest.mark.parametrize(
    ("path", "rejects"),
    [
        ("requirements/base.in", True),
        ("requirements/quality.in", False),
        ("_dot_github__checks__requirements.txt", False),
    ],
)
def test_a_hole_in_a_tool_of_developers_does_not_reject(versions, monkeypatch, path, rejects):
    hole = {"name": "CVE-1", "summary": "Bad", "severity": "HIGH", "fixed": "1.1"}
    monkeypatch.setattr(libraries, "run", lambda *_, **__: "example==1.0\n")
    monkeypatch.setattr(libraries, "_ask", lambda used: {library: [hole] for library in used})
    versions.before()
    versions.after(**{path: "example==1.0\n"})
    assert run_check("libraries", versions.head, versions.base).rejects is rejects
