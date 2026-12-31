"""No password, key or token may be in the code, nor in a commit of the pull request (Git keeps what a later commit removes)."""

import hashlib
import json
import tempfile
from pathlib import Path

from .core import TOOLS, Problem, run

FIX = "Take it out, put it in the server's settings, and make a new one: this one is no longer secret."


def secrets(repo):
    """The files as they are now."""
    return _scan(["dir", repo.root], repo)


def secrets_of_commits(repo, commits):
    """The commits of the pull request; ``commits`` are options of ``git log``."""
    found = _scan(["git", repo.root, f"--log-opts=--no-merges {commits}"], repo, in_history=True)
    if not found:
        return []
    # A value that is marked as harmless by now was harmless in the earlier commits too.
    now = {problem.key for problem in secrets(repo)}
    marked = {problem.key for problem in _scan(["dir", repo.root, "--ignore-gitleaks-allow"], repo)} - now
    return [problem for problem in found if problem.key not in marked]


def _scan(what, repo, in_history=False):
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        options = ["--config", TOOLS / "secrets.toml", "--report-format", "json", "--report-path", report]
        run(["gitleaks", *what, *options, "--exit-code", "0", "--no-banner", "--log-level", "error"])
        rows = json.loads(report.read_text(encoding="utf-8")) if report.exists() else []
    tracked = set(repo.files(everything=True))
    known, problems = set(), []
    for row in rows or []:
        path = str(row["File"]).removeprefix(f"{repo.root}/")
        # The secret itself is never kept or shown, only a mark to recognise it.
        mark = hashlib.sha256(row["Secret"].encode()).hexdigest()[:16]
        if (path, mark) in known or not (in_history or path in tracked):
            continue
        known.add((path, mark))
        where = f" in commit {row['Commit'][:9]}" if in_history else ""
        text = f"looks like a secret: {row['Description'].split('.')[0].strip()}{where}"
        problems.append(Problem(path, row["StartLine"], row["RuleID"], text, FIX, key=mark))
    return problems
