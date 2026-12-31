"""Code that is hard to keep: functions that are too long or too branched, and blocks copied from somewhere else."""

import hashlib
import json
import re
from collections import defaultdict

from .core import TOOLS, Problem, run
from .python import ruff

BLOCK = 10  # equal lines that count as a copy
SCRIPT_BRANCHES = 20
SPLIT = "Move parts of it into functions of their own."
TOO_BIG = {
    "C901": ("branches", SPLIT),
    "PLR0915": ("statements", SPLIT),
    "PLR0913": ("arguments", "Pass one object that holds them."),
}


def size(repo):
    """Functions over the limits. A function that was over a limit before and grew counts as new."""
    for found in ruff(repo, list(TOO_BIG), "clean"):
        what, advice = TOO_BIG[found.rule]
        value, limit = re.search(r"\((\d+) > (\d+)\)", found.message).groups()
        name = re.search(r"def (\w+)", found.key)
        name = name[1] if name else found.key
        text = f"{name}() has {value} {what}; the limit is {limit}."
        yield Problem(found.file, found.line, f"too-many-{what}", text, advice, key=name, size=int(value))
    yield from _scripts(repo)


def _scripts(repo):
    files = [path for path in repo.files("*.js", "*.jsx", "*.mjs") if not re.search(r"\.min\.|\.test\.jsx?$", path)]
    unfinished = repo.settings.of("syntax", "jinja")
    if unfinished:
        files = [path for path in files if path not in set(repo.files(*unfinished))]
    if not files:
        return
    answer = run(["node", TOOLS / "js" / "size.mjs"], stdin=json.dumps({"root": str(repo.root), "files": files}))
    for row in json.loads(answer):
        name, branches = row["name"], row["branches"]
        if branches > SCRIPT_BRANCHES:
            text = f"{name}() has {branches} branches; the limit for scripts is {SCRIPT_BRANCHES}."
            yield Problem(row["file"], row["line"], "too-many-branches", text, SPLIT, key=name, size=branches)


def copies(repo):
    """Blocks of ten or more equal lines that are in two places."""
    places, lines = defaultdict(list), {}
    for path in repo.files("*.py", "*.js", "*.jsx", "*.mjs", "*.html"):
        if re.search(r"/migrations/|(^|/)tests?/|(^|/)test_|\.test\.jsx?$|\.min\.|/settings/", path):
            continue
        rows = _code_lines(repo.read(path), path)
        lines[path] = rows
        for start in range(len(rows) - BLOCK + 1):
            places[_mark(rows[start : start + BLOCK])].append((path, start))
    copied = defaultdict(dict)
    for found in places.values():
        for path, start in found if len(found) > 1 else ():
            other = next(place for place in found if place != (path, start))
            copied[path][start] = other
    for path, starts in copied.items():
        for first, last in _runs(sorted(starts)):
            other_path, other_start = starts[first]
            block = lines[path][first : last + BLOCK]
            where = f"line {lines[other_path][other_start][0]}" if other_path == path else other_path
            text = f"{len(block)} lines are the same as in {where}."
            yield Problem(
                path,
                block[0][0],
                "copied-block",
                text,
                "Put them in one place and use them from both.",
                key=_mark(block[:BLOCK]),
                size=len(block),
            )


def _code_lines(source, path):
    """Line number and text of the lines that hold code: no empty lines, remarks, imports or lone brackets."""
    rows = []
    for number, line in enumerate(source.splitlines(), 1):
        text = re.sub(r"\s+", " ", line.strip())
        if len(text) < 4 or text.startswith(("#", "//", "*", "/*", "import ", "from ", "<!--")):
            continue
        if path.endswith(".html") and re.fullmatch(r"</?\w+>|% ?end\w+|\{% end\w+ %\}", text):
            continue
        rows.append((number, text))
    return rows


def _mark(rows):
    return hashlib.sha1("\n".join(text for _, text in rows).encode(), usedforsecurity=False).hexdigest()[:16]


def _runs(numbers):
    """The first and last number of each run without a gap."""
    first = last = None
    for number in numbers:
        if last is not None and number == last + 1:
            last = number
            continue
        if first is not None:
            yield first, last
        first = last = number
    if first is not None:
        yield first, last
