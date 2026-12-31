"""Pages opened in a real browser: what goes wrong on them, and what looks different with the pull request."""

import base64
import hashlib
import html
import io
import json
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

from .core import TOOLS, CheckError, Problem, run
from .serve import serve, status

FILE = "pages.yml"  # in the folder .github of the repository
OUT = Path("/tmp/checks/pages")  # the workflow takes the report from here
REPORT = OUT / "pictures.html"
NOISE = 24  # of 255: a smaller difference of a colour is the same colour for the eye
SPECKS = 12  # so many different pixels are the edges of letters
SHOWN = 150  # pictures in the report
AROUND = 80  # pixels shown above and below a change

FIXES = {
    "page-broken": "Open the page yourself; the log of the server says why.",
    "page-too-slow": "Look for a request that never ends.",
    "script-error": "Open the page with the developer tools and correct the script.",
    "file-missing": "Correct the address, or add the file.",
    "broken-link": "Correct the link or remove it.",
    "broken-picture": "Correct the address, or add the picture.",
    "wider-than-the-window": "Let it wrap, or give it a scroll bar of its own.",
    "confidential-in-the-console": "Remove the line: everybody can open the console.",
}
ACCESSIBILITY = "https://dequeuniversity.com/rules/axe/4.14/"
CONFIDENTIAL = re.compile(
    r"[\w.+-]+@[\w-]+\.\w+|\b(password|passwd|secret|api[ _-]?key|token|session ?id|csrf\w*)\b\W{0,3}[:=]\W{0,3}\S",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Opened:
    """What the browser saw of one version."""

    folder: Path
    views: list
    broken_links: dict  # address -> [status, name of a view that has it]


def pages(repo):
    """Every page opens, loads all it needs, works without errors and can be used by everybody."""
    seen = _opened(repo)
    found = defaultdict(list)  # the same on many pages, or at many places of one, is one problem
    for view in seen.views:
        name = view["name"]
        if view["status"] >= 400:
            why = f" ({view['why']})" if view.get("why") else ""
            found["page-broken", f"the page answers {view['status']}{why}"].append((name, ""))
        for one in view["problems"]:
            found[one["rule"], one["text"]].append((name, one["where"]))
        for said in view["console"]:
            if hit := CONFIDENTIAL.search(said):
                before = re.sub(r"\W+", " ", said[: hit.start()])[-60:].strip()
                text = f"the console of the browser shows something confidential, after “{before}”"
                found["confidential-in-the-console", text].append((name, ""))
    for address, (code, name) in seen.broken_links.items():
        found["broken-link", f"a link leads to {address}, which answers {code}"].append((name, ""))
    for (rule, text), places in found.items():
        names = list(dict.fromkeys(name for name, _ in places))
        where = [place for place in dict.fromkeys(place for _, place in places) if place and place not in text]
        message = f"{_some(names)}: {text}" + (f" ({_some(where, 1)})" if where else "")
        fix = FIXES.get(rule) or f"See {ACCESSIBILITY}{rule.removeprefix('accessibility-')}"
        # Two colours are one mistake, wherever they meet. Of all others, one more place is a new one.
        size = 1 if rule == "accessibility-color-contrast" else len({place for _, place in places})
        yield Problem(f".github/{FILE}", _line(repo, names[0]), rule, message, fix, key=text, size=size)


def screenshots(repo, changes):
    """What looks different. A person decides whether it should: the report shows both pictures."""
    now, before = _opened(repo), _opened(changes.before)
    earlier = {view["name"]: view["parts"] for view in before.views}
    different, count = [], 0
    for view in now.views:
        was = {part["name"]: part for part in earlier.get(view["name"], [])}
        rows = []
        for part in view["parts"]:
            count += 1
            old = was.pop(part["name"], None)
            pictures = before.folder / old["file"] if old else None, now.folder / part["file"]
            if share := _share(*pictures):
                rows.append((view["name"], part["title"], share, *pictures))
        rows += [(view["name"], old["title"], "gone", before.folder / old["file"], None) for old in was.values()]
        if rows:
            titles = _some([title for _, title, *_ in rows], 8)
            text = f"{view['name']}: {len(rows)} of {len(view['parts'])} pictures changed: {titles}."
            fix = "Look at the report “pictures” of this run: is every change meant?"
            yield Problem(f".github/{FILE}", _line(repo, view["name"]), "looks-different", text, fix, hint=True)
        different += rows
    REPORT.unlink(missing_ok=True)
    if different:
        REPORT.write_text(_report(different), encoding="utf-8")
    print(f"{len(different)} of {count} pictures changed." + (f" Before and after: {REPORT}" if different else ""))


def _opened(repo):
    """Open the pages of this version, once for all checks of a run."""
    settings = repo.settings.file(FILE)
    if not settings:
        raise CheckError(f".github/{FILE} must name the pages to open.")
    folder = OUT / _version(repo.root)
    found = folder / "found.json"
    if not found.exists():
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        with serve(repo, settings, folder / "server.log") as site:
            views = list(_views(settings, site))
            asked = {"views": views, "parts": settings.get("parts"), "pictures": str(folder)}
            seen = json.loads(run(["node", TOOLS / "js" / "pages.mjs"], stdin=json.dumps(asked)))
            links = _broken(seen, views) if settings.get("links", True) else {}
        found.write_text(json.dumps({"views": seen, "broken_links": links}), encoding="utf-8")
    return Opened(folder, **json.loads(found.read_text(encoding="utf-8")))


def _version(root):
    """A name for exactly these files: the commit, and what has changed since."""
    changed = run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root)
    state = [run(["git", "rev-parse", "HEAD"], cwd=root), changed, run(["git", "diff", "HEAD"], cwd=root)]
    return hashlib.sha256("\0".join(state).encode()).hexdigest()[:16]


def _views(settings, site):
    """What the browser opens: every page of the settings in every look, and the pages the server names once."""
    looks = settings.get("looks") or {"": {}}
    for page, said in (settings.get("pages") or {}).items():
        for look, more in looks.items():
            about = {**(said if isinstance(said, dict) else {"path": said}), **more}
            yield {**_view(about, site), "name": f"{page} ({look})" if look else page, "picture": True}
    for page in site.pages if settings.get("every") else ():
        if not any(f"No module named '{package}" in page["why"] for package in site.missing):
            yield {**_view(page, site), "name": page["name"], "picture": False, "why": page["why"]}


def _view(about, site):
    """One page as one person sees it. A path may name an object: /courses/{course_id}/about."""
    path = re.sub(r"\{([^{}]+)\}", lambda name: site.values[name[1]], about["path"])
    cookies = {**site.cookies.get(about.get("as", "visitor"), {}), **about.get("cookies", {})}
    return {"address": site.address.rstrip("/") + path, "cookies": cookies, "width": about.get("width")}


def _broken(views, asked):
    """The links of the pages that lead nowhere: neither for a visitor nor for the person who sees them."""
    first = {}
    for view in views:
        for address in view["links"]:
            first.setdefault(address.split("?")[0], view["name"])
    cookies = {view["name"]: view["cookies"] for view in asked}
    broken = {}
    for address, name in first.items():
        code = status(address)
        if code >= 400 and cookies[name]:
            code = status(address, cookies[name])
        if not 0 < code < 400:
            broken[address] = [code, name]
    return broken


def _line(repo, name):
    """The line of the settings that names this page."""
    page = name.rpartition(" (")[0] or name
    before, _, pages_ = (repo.settings.text(FILE) or "").partition("\npages:\n")
    lines = enumerate(pages_.splitlines(), before.count("\n") + 3)
    return next((number for number, line in lines if line.strip().startswith(f"{page}:")), 1)


def _some(names, count=3):
    """The first names, and how many there are besides."""
    more = len(names) - count
    return ", ".join(names[:count]) + (f" and {more} more" if more > 0 else "")


def _share(before, after):
    """How much of a picture has changed, in words. Nothing when it looks the same."""
    if not before:
        return "new"
    with Image.open(before) as one, Image.open(after) as two:
        if one.size != two.size:
            return f"{one.width} × {one.height} pixels, now {two.width} × {two.height}"
        difference = ImageChops.difference(one.convert("RGB"), two.convert("RGB")).convert("L")
        count = sum(difference.histogram()[NOISE:])
        return f"{max(100 * count / (one.width * one.height), 0.01):.2g}%" if count > SPECKS else ""


def _report(rows):
    """One file that shows every changed part, before and after."""
    shown = ""
    for view, title, share, *files in rows[:SHOWN]:
        before, after = _cut(*(file and Image.open(file).convert("RGB") for file in files))
        shown += (
            f"<section><h2>{html.escape(title)}</h2><p>{html.escape(view)} · {html.escape(share)}</p><div>"
            f"{_picture('Before', before)}{_picture('After', after)}</div></section>"
        )
    more = f"<p>{len(rows) - SHOWN} more are not shown.</p>" if len(rows) > SHOWN else ""
    style = (
        "body{font:16px/1.5 system-ui,sans-serif;margin:2rem;background:#f6f6f6;color:#222}"
        "section{margin:0 0 2.5rem;padding:1rem 1.5rem;background:#fff;border:1px solid #ccc;border-radius:8px}"
        "h2{margin:0;font-size:1.25rem}div{display:flex;flex-wrap:wrap;gap:1.5rem;align-items:flex-start}"
        "figure{flex:1 1 20rem;min-width:0;margin:0}img{max-width:100%;border:1px solid #ccc}"
    )
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Changed pictures</title><style>{style}</style>'
        f"<h1>{len(rows)} pictures changed</h1>{shown}{more}</html>"
    )


def _cut(before, after):
    """The changed rows of both pictures with some around them. When the height changed, all that follows moved."""
    if not before or not after or before.width != after.width:
        return before, after
    shared = (0, 0, before.width, min(before.height, after.height))
    difference = ImageChops.difference(before.crop(shared), after.crop(shared)).convert("L")
    place = difference.point(lambda value: 255 * (value >= NOISE)).getbbox()
    top = max((place[1] if place else shared[3]) - AROUND, 0)
    ends = [picture.height for picture in (before, after)]
    if place and ends[0] == ends[1]:
        ends = [min(place[3] + AROUND, ends[0])] * 2
    pictures = zip((before, after), ends, strict=True)
    return [picture.crop((0, top, picture.width, end)) for picture, end in pictures]


def _picture(title, picture):
    if not picture:
        return f"<figure><figcaption>{title}: not there</figcaption></figure>"
    file = io.BytesIO()
    picture.save(file, "WEBP", quality=80)
    data = base64.b64encode(file.getvalue()).decode()
    return f'<figure><figcaption>{title}</figcaption><img alt="{title}" src="data:image/webp;base64,{data}"></figure>'
