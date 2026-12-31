"""Pages opened in a real browser: what goes wrong on them, and what looks different with the pull request."""

import base64
import contextlib
import functools
import hashlib
import html
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

from .core import TOOLS, CheckError, Problem, run

FILE = "pages.yml"  # in the folder .github of the repository
OUT = Path("/tmp/checks/pages")  # the workflow takes the report from here
REPORT = OUT / "pictures.html"
START = 90  # seconds the server may need
NOISE = 24  # of 255: a smaller difference of a colour is the same colour for the eye
SPECKS = 12  # so many different pixels are the edges of letters
SHOWN = 150  # pictures in the report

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
    place = functools.partial(_line, repo)
    for view in seen.views:
        name = view["name"]
        if view["status"] >= 400:
            text = f"{name}: the page answers {view['status']}."
            yield Problem(f".github/{FILE}", place(name), "page-broken", text, FIXES["page-broken"], key=name)
        for found in view["problems"]:
            rule, where = found["rule"], found["where"]
            text = f"{name}: {found['text']}" + (f" ({where})" if where and where not in found["text"] else "")
            fix = FIXES.get(rule) or f"See {ACCESSIBILITY}{rule.removeprefix('accessibility-')}"
            yield Problem(
                f".github/{FILE}", place(name), rule, text, fix, key=f"{name} {where}", size=_size(found["text"])
            )
        for said in view["console"]:
            if found := CONFIDENTIAL.search(said):
                rule, key = "confidential-in-the-console", re.sub(r"\W+", " ", said[: found.start()])[-60:]
                text = f"{name}: the console of the browser shows something confidential, after “{key.strip()}”."
                yield Problem(f".github/{FILE}", place(name), rule, text, FIXES[rule], key=f"{name} {key}")
    for address, (status, name) in seen.broken_links.items():
        text = f"{name}: a link leads to {address}, which answers {status}."
        yield Problem(f".github/{FILE}", place(name), "broken-link", text, FIXES["broken-link"], key=address)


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
            names = [title for _, title, *_ in rows]
            more = f" and {len(names) - 8} more" if len(names) > 8 else ""
            text = (
                f"{view['name']}: {len(rows)} of {len(view['parts'])} pictures changed: {', '.join(names[:8])}{more}."
            )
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
        views = list(_views(settings))
        asked = {"views": views, "parts": settings.get("parts"), "pictures": str(folder)}
        with _server(repo, settings, folder / "server.log"):
            seen = json.loads(run(["node", TOOLS / "js" / "pages.mjs"], stdin=json.dumps(asked)))
            links = _broken(seen) if settings.get("links", True) else {}
        found.write_text(json.dumps({"views": seen, "broken_links": links}), encoding="utf-8")
    return Opened(folder, **json.loads(found.read_text(encoding="utf-8")))


def _version(root):
    """A name for exactly these files: the commit, and what has changed since."""
    changed = run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root)
    state = [run(["git", "rev-parse", "HEAD"], cwd=root), changed, run(["git", "diff", "HEAD"], cwd=root)]
    return hashlib.sha256("\0".join(state).encode()).hexdigest()[:16]


def _views(settings):
    """Every page in every look: {name, address, cookies, width}."""
    looks = settings.get("looks") or {"": {}}
    for page, said in settings["pages"].items():
        about = said if isinstance(said, dict) else {"path": said}
        for look, more in looks.items():
            view = {**about, **more, "cookies": {**about.get("cookies", {}), **more.get("cookies", {})}}
            address = settings["address"].rstrip("/") + view.pop("path")
            yield {**view, "name": f"{page} ({look})" if look else page, "address": address}


@contextlib.contextmanager
def _server(repo, settings, log):
    """Serve the pages of this version as long as the block runs."""
    address = settings["address"]
    if _answer(address):
        raise CheckError(f"Something else answers at {address} already.")
    with log.open("w") as output:
        program = subprocess.Popen(
            shlex.split(settings["server"]), cwd=repo.root, start_new_session=True, stdout=output, stderr=output
        )
    try:
        end = time.monotonic() + START
        while not _answer(address):
            if program.poll() is not None or time.monotonic() > end:
                raise CheckError(f"The server of the pages did not start: {log.read_text()[-1500:]}")
            time.sleep(0.3)
        yield
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(program.pid, signal.SIGTERM)
        program.wait(timeout=20)


def _answer(address):
    """The status an address answers with; 0 when nobody is there."""
    try:
        with urllib.request.urlopen(address, timeout=30) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0


def _broken(views):
    """The links of the pages that lead nowhere."""
    first = {}
    for view in views:
        for address in view["links"]:
            first.setdefault(address.split("?")[0], view["name"])
    answers = {address: _answer(address) for address in first}
    return {address: [status, first[address]] for address, status in answers.items() if not 0 < status < 400}


def _line(repo, name):
    """The line of the settings that names this page."""
    page = name.rpartition(" (")[0] or name
    lines = (repo.settings.text(FILE) or "").splitlines()
    return next((number for number, line in enumerate(lines, 1) if line.strip().startswith(f"{page}:")), 1)


def _size(text):
    """How bad it is, when the text says so: the missing contrast, or the pixels that do not fit."""
    if found := re.search(r"a contrast of ([\d.]+), it needs ([\d.]+)", text):
        return round(100 * (float(found[2]) - float(found[1])))
    found = re.match(r"(\d+) pixels wide", text)
    return int(found[1]) if found else 0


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
    shown = "".join(
        f"<section><h2>{html.escape(title)}</h2><p>{html.escape(view)} · {html.escape(share)}</p><div>"
        f"{_picture('Before', before)}{_picture('After', after)}</div></section>"
        for view, title, share, before, after in rows[:SHOWN]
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


def _picture(title, file):
    if not file:
        return f"<figure><figcaption>{title}: not there</figcaption></figure>"
    data = base64.b64encode(file.read_bytes()).decode()
    return f'<figure><figcaption>{title}</figcaption><img alt="{title}" src="data:image/png;base64,{data}"></figure>'
