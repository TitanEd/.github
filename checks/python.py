"""Ruff: errors and bad habits in Python, the format, and names that do not exist."""

import json
import re
import warnings

from .core import TOOLS, Problem, run

# E, W: layout. F: unused and wrong names. I: order of imports. B: likely bugs. DJ: Django. DTZ: dates without a time
# zone. LOG: logging. PGH004: "noqa" remarks that hide everything. PL: Pylint. T20: print().
LINT = ["E", "W", "F", "I", "B", "C4", "DJ", "DTZ", "LOG", "PGH004", "PIE", "PLE", "PLW", "T20"]
DOCSTRINGS = ["D100", "D101", "D103", "D419"]
# Matters of taste, or the formatter's business.
NOT_ASKED = ["E501", "W191", "B905", "C408", "DTZ007", "PLW2901"]
# Names, imports and text formats that fail when the line runs.
NAMES = ["F50", "F52", "F601", "F602", "F63", "F70", "F82", "PLE", "B018", "E9"]


def lint(repo):
    """Rules that point to bugs or to code that is hard to read."""
    chosen = LINT + (DOCSTRINGS if repo.settings.of("lint", "docstrings", True) else [])
    return [found for found in ruff(repo, chosen, "lint") if not _belongs_to(found.rule, NAMES)]


def names(repo):
    """Names and imports that do not exist."""
    return ruff(repo, NAMES, "names")


def ruff(repo, select, check):
    """Run Ruff with some of its rules on our own Python files."""
    files = _readable(repo)
    if not files:
        return []
    ignored = NOT_ASKED + repo.settings.of(check, "ignore", [])
    options = ["--config", TOOLS / "ruff.toml", "--no-cache", "--output-format", "json", "--exit-zero"]
    options += ["--ignore", ",".join(ignored)]
    rows = json.loads(run(["ruff", "check", *options, "--select", ",".join(select), *files], cwd=repo.root))
    return [_problem(repo, row) for row in rows]


def _problem(repo, row):
    path = str(row["filename"]).removeprefix(f"{repo.root}/")
    line = row["location"]["row"]
    fix = (row.get("fix") or {}).get("message") or f"See {row['url']}" if row.get("url") else ""
    # The text of the line identifies the problem: line numbers move with every change.
    return Problem(path, line, row["code"] or "syntax", row["message"], fix, key=repo.line(path, line))


def _belongs_to(rule, groups):
    return any(rule.startswith(group) for group in groups)


def _readable(repo, inside=None):
    """Our Python files without those that have a syntax error; the syntax check reports them."""
    readable = []
    for path in repo.files("*.py", inside=inside):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(repo.read(path), path, "exec", dont_inherit=True)
            readable.append(path)
        except (SyntaxError, ValueError):
            pass
    return readable


def formatting(repo):
    """Lines the formatter would write differently."""
    files = _readable(repo, inside=repo.settings.of("format", "only"))
    if not files:
        return
    width = repo.settings.of("format", "line_length", 120)
    options = ["--config", TOOLS / "ruff.toml", "--config", f"line-length={width}", "--no-cache", "--diff"]
    diff = run(["ruff", "format", *options, *files], cwd=repo.root, ok=(0, 1))
    path = None
    for part in re.split(r"^(?=--- |@@ )", diff, flags=re.MULTILINE):
        if part.startswith("--- "):
            path = part[4:].split("\n", 1)[0].strip()
        elif match := re.match(r"@@ -(\d+)", part):
            lines = part.splitlines()[1:]
            before = next((number for number, line in enumerate(lines) if line[:1] in "-+"), 0)
            changed = "\n".join(line for line in lines if line[:1] in "-+")
            text = "not in the common format"
            yield Problem(path, int(match[1]) + before, "format", text, "Run 'ruff format' on the file.", key=changed)
