"""What a page needs must exist: files, pictures, other templates and the pages it links to."""

import concurrent.futures
import functools
import os
import posixpath
import re
import urllib.error
import urllib.request
from pathlib import Path

from .core import CheckError, Problem, fits, run
from .templates import without_remarks

STATIC = re.compile(
    r"""(?:static\.url|staticfiles_storage\.url)\(\s*(['"])(?P<call>[^'"{}$]+)\1\s*\)"""
    r"""|\{%\s*static\s+(['"])(?P<tag>[^'"]+)\3"""
    r"""|(?:src|href)\s*=\s*(['"])/static/(?P<fixed>[^'"${}]+)\5"""
)
INCLUDED = re.compile(
    r"""<%(?:include|inherit|namespace)\b[^>]*?file\s*=\s*(['"])(?P<mako>[^'"${}]+)\1"""
    r"""|\{%\s*(?:include|extends)\s+(['"])(?P<django>[^'"]+)\3"""
)
STYLE_FILE = re.compile(r"url\(\s*(['\"]?)(?P<file>[^)'\"]+)\1\s*\)")
FIX = "Correct the name, or add the file."
FROM_DJANGO = ("admin/**", "registration/**", "rest_framework/**")


def links(repo):
    """Files, pictures and templates that a page names but that do not exist."""
    known = _Known(repo)
    for path in repo.files("*.html"):
        source = _without_comments(without_remarks(repo.read(path)))
        for match in STATIC.finditer(source):
            name = match["call"] or match["tag"] or match["fixed"]
            if not known.static(name):
                yield _missing(repo, path, source, match, f"The file {name} does not exist.")
        for match in INCLUDED.finditer(source):
            name = match["mako"] or match["django"]
            if not known.template(name, path):
                yield _missing(repo, path, source, match, f"The template {name} does not exist.")
    for path in repo.files("*.css"):
        source = re.sub(r"/\*.*?\*/", _empty, repo.read(path), flags=re.DOTALL)
        for match in STYLE_FILE.finditer(source):
            name = match["file"].strip()
            if not re.match(r"data:|https?:|//|#|%23|about:|var\(", name) and not known.beside(name, path):
                yield _missing(repo, path, source, match, f"The file {name} does not exist.")


def _missing(repo, path, source, match, message):
    line = source.count("\n", 0, match.start()) + 1
    return Problem(path, line, "missing-file", message, FIX, key=message)


def _empty(match):
    return "\n" * match[0].count("\n")


def _without_comments(source):
    return re.sub(r"<!--.*?-->", _empty, source, flags=re.DOTALL)


class _Known:
    """The files a page can use: ours, those of the platform, and what the settings say other packages bring."""

    STATIC_FOLDERS = ("lms/static", "common/static", "cms/static", "themes")

    def __init__(self, repo):
        self.ours = set(repo.files(everything=True))
        self.elsewhere = [*FROM_DJANGO, *repo.settings.of("links", "elsewhere", [])]
        self.platform = platform_files()

    @functools.cached_property
    def templates(self):
        return {name for path in self.ours | self.platform for name in _template_names(path)}

    @functools.cached_property
    def statics(self):
        found = {path.split("/static/", 1)[1] for path in self.ours | self.platform if "/static/" in path}
        # The platform's build turns these into style sheets and scripts.
        return found | {re.sub(r"\.scss$", ".css", name).replace("sass/", "css/") for name in found}

    def static(self, name):
        name = re.split(r"[?#]", name)[0].lstrip("/")
        return not name or name.endswith("/") or name in self.statics or fits(name, self.elsewhere)

    def template(self, name, used_in):
        names = {name.lstrip("/")}
        for own_name in _template_names(used_in) or [used_in]:
            names.add(posixpath.normpath(posixpath.join(posixpath.dirname(own_name), name)))
        return bool(names & self.templates) or any(fits(one, self.elsewhere) for one in names)

    def beside(self, name, style_sheet):
        name = re.split(r"[?#]", name)[0]
        if name.startswith("/static/"):
            return self.static(name[8:])
        if name.startswith("/"):
            return True
        target = posixpath.normpath(posixpath.join(posixpath.dirname(style_sheet), name))
        return target in self.ours or ("/static/" in target and self.static(target.split("/static/", 1)[1]))


def _template_names(path):
    """The names a template can be asked for: the path behind each folder called ``templates``."""
    parts = path.split("/")
    folders = [number for number, part in enumerate(parts[:-1]) if part in ("templates", "mako_templates")]
    return ["/".join(parts[number + 1 :]) for number in folders]


@functools.lru_cache(maxsize=1)
def platform_files():
    """The names of all files of the platform."""
    folder = os.environ.get("PLATFORM", "")
    if not (Path(folder) / ".git").exists():
        raise CheckError("The platform's source is missing (PLATFORM names its folder).")
    return set(run(["git", "ls-files", "-z"], cwd=folder).split("\0"))


ADDRESS = re.compile(r"""(?:href|src)\s*=\s*(['"])(?P<address>https?://[^'"${}\s]+)\1""")


def outside_links(repo):
    """Links to other websites that lead nowhere. A site that does not answer in time is only a hint."""
    places = {}
    for path in repo.files("*.html"):
        source = _without_comments(without_remarks(repo.read(path)))
        for match in ADDRESS.finditer(source):
            places.setdefault(match["address"], (path, source.count("\n", 0, match.start()) + 1))
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        answers = dict(zip(places, pool.map(_open, places)))
    for address, (gone, answer) in answers.items():
        if answer:
            path, line = places[address]
            text = f"{address} {'does not exist' if gone else 'did not answer as expected'} ({answer})."
            key = f"{address} {'gone' if gone else 'unsure'}"
            yield Problem(path, line, "outside-link", text, "Correct or remove the link.", key=key, hint=not gone)


def _open(address):
    """Whether the page is gone for sure, and what went wrong ("" when it is there)."""
    request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0 (link check)"})
    try:
        with urllib.request.urlopen(request, timeout=15):
            return False, ""
    except urllib.error.HTTPError as error:
        return error.code in (404, 410), f"code {error.code}" if error.code not in (401, 403, 405, 429, 999) else ""
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = str(getattr(error, "reason", error))
        return "Name or service not known" in reason, reason[:80]
