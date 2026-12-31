"""
What every check shares: the repository under test, its settings, and the comparison with the version before the
pull request.

A check is a function that takes a ``Repo`` and returns the problems it finds. It runs twice, on the code with the pull
request and on the code before it, so that a pull request answers for the problems it adds and not for older ones.
"""

import functools
import os
import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parent.parent / "tools"
SETTINGS_FILE = ".github/checks.yml"
MODES = {
    "all": "every problem rejects the pull request",
    "new": "only problems the pull request adds reject it",
    "report": "problems are only listed",
}


class CheckError(Exception):
    """The check itself could not run (a missing tool, wrong settings). The pull request is not accepted then."""


class DoesNotStart(CheckError):
    """A version of the code whose pages cannot be opened. When it is the one before, there is nothing to compare with."""

    def __init__(self, root, said):
        super().__init__(said)
        self.root = root


@dataclass(frozen=True)
class Problem:
    """One problem in one file."""

    file: str
    line: int
    rule: str
    message: str
    fix: str = ""
    # What identifies the problem when its line moves. The message by default.
    key: str = ""
    # A hint is shown but never rejects a pull request: the rule cannot be sure.
    hint: bool = False
    # How big the problem is, for those that can grow. A problem that grew counts as new.
    size: int = 0
    # The repository lists it as a known problem that waits to be solved.
    known: bool = False
    # The functions it comes from, as (file, first line, last line). Only a pull request that changes one of them can
    # have made it bigger.
    depends: tuple = ()
    # Where to look for the same problem in the version before, for the checks that need long.
    shown_by: str = ""

    @property
    def identity(self):
        return self.rule, self.key or self.message


def run(command, cwd=None, ok=(0,), stdin=None, env=None, both=False):
    """
    Run a tool and return what it prints. ``ok`` lists its normal exit codes (many tools use 1 for "found some").
    ``both`` adds what it says about errors.
    """
    try:
        done = subprocess.run(
            [str(part) for part in command],
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            env={**os.environ, **(env or {})},
            check=False,
        )
    except FileNotFoundError as error:
        raise CheckError(f"{command[0]} is not installed") from error
    if done.returncode not in ok:
        said = (done.stderr or done.stdout).strip()[-1500:]
        raise CheckError(f"{Path(str(command[0])).name} stopped with code {done.returncode}: {said}")
    return done.stderr + done.stdout if both else done.stdout


@functools.cache
def _glob(pattern):
    """``**`` stands for any folders, ``*`` for anything inside one name. A pattern without a slash fits in any folder."""
    if "/" not in pattern:
        pattern = f"**/{pattern}"
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", pattern)
    wild = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(wild.get(part, re.escape(part)) for part in parts) + r"\Z")


def fits(path, patterns):
    """Whether the path fits one of the patterns."""
    return any(_glob(pattern).match(path) for pattern in patterns or ())


class Settings:
    """
    The repository's ``.github/checks.yml``. Both versions use those of the pull request, also what the other files in
    ``.github`` say: a page or a library that is only listed now was there before.
    """

    def __init__(self, data=None, root=None):
        data = data or {}
        self.root = root
        unknown = set(data) - {"checks", "not_ours", "settings"}
        if unknown:
            raise CheckError(f"{SETTINGS_FILE}: unknown entries {', '.join(sorted(unknown))}")
        self.modes = data.get("checks") or {}
        self.not_ours = data.get("not_ours") or []
        self._settings = data.get("settings") or {}
        for name, mode in self.modes.items():
            if mode not in MODES:
                raise CheckError(f"{SETTINGS_FILE}: '{name}: {mode}' must be one of {', '.join(MODES)}")

    @classmethod
    def read(cls, root):
        path = Path(root) / SETTINGS_FILE
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None, Path(root))

    def text(self, name):
        """A file in the folder ``.github`` of the pull request, or None."""
        path = self.root and self.root / ".github" / name
        return path.read_text(encoding="utf-8") if path and path.is_file() else None

    def file(self, name):
        """What such a file says."""
        return yaml.safe_load(self.text(name) or "")

    def mode(self, check):
        return self.modes.get(check, "new")

    def of(self, check, name, default=None):
        """One setting of a check."""
        return (self._settings.get(check) or {}).get(name, default)


class Repo:
    """One version of the repository under test. ``only`` limits it to some files."""

    def __init__(self, root, settings, only=None):
        self.root = Path(root).resolve()
        self.settings = settings
        self.only = only

    @functools.cached_property
    def _tracked(self):
        if (self.root / ".git").exists():
            listed = run(["git", "ls-files", "-z"], cwd=self.root).split("\0")
        else:  # a folder with generated files
            listed = sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))
        chosen = [path for path in listed if path and (self.only is None or path in self.only)]
        return [path for path in chosen if (self.root / path).is_file()]

    def files(self, *patterns, inside=None, everything=False):
        """Our own files that fit the patterns; ``everything`` adds the files we did not write."""
        return [
            path
            for path in self._tracked
            if (not patterns or fits(path, patterns))
            and (inside is None or fits(path, inside))
            and (everything or not fits(path, self.settings.not_ours))
        ]

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8", errors="replace")

    def line(self, path, number):
        """The text of one line, without the spaces around it."""
        lines = self._lines(path)
        return lines[number - 1].strip() if 0 < number <= len(lines) else ""

    @functools.lru_cache(maxsize=4096)  # noqa: B019 - two of these exist per run
    def _lines(self, path):
        return self.read(path).splitlines()


class Changes:
    """What the pull request changes: the lines it adds, and the files it changes, renames or deletes."""

    def __init__(self, head=None, base=None, settings=None):
        self.added = defaultdict(set)
        self.files = {}  # name with the pull request -> name before it (None for a new file)
        self.deleted = set()
        self.before = Repo(base, settings) if base else None  # the version before the pull request
        if not base:
            return
        versions = [self._commit(base), self._commit(head)]
        for row in run(["git", "diff", "--name-status", "-M", *versions], cwd=head).splitlines():
            kind, *paths = row.split("\t")
            if kind == "D":
                self.deleted.add(paths[0])
            else:
                self.files[paths[-1]] = None if kind == "A" else paths[0]
        self._read(run(["git", "diff", "--no-color", "--no-ext-diff", "-M", "-U0", *versions], cwd=head))

    def touch(self, problem):
        """Whether the pull request changes one of the functions the problem comes from."""
        return not problem.depends or any(
            first <= line <= last for file, first, last in problem.depends for line in self.added.get(file, ())
        )

    @staticmethod
    def _commit(folder):
        return run(["git", "rev-parse", "HEAD"], cwd=folder).strip()

    def _read(self, diff):
        path = None
        for line in diff.splitlines():
            if line.startswith("diff --git "):
                path = None
            elif line.startswith("+++ b/"):
                path = line[6:]
            elif path and (hunk := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)):
                start, count = int(hunk[1]), int(hunk[2] or 1)
                self.added[path].update(range(start, start + count))


def compare(head, base, changes, local=False):
    """
    Split the problems into new and old ones. A problem is old when the version before the pull request had the same
    one, at least as big, in the same file. Of several equal ones, those on changed lines are the new ones.

    ``local`` says that a problem depends on nothing but its own file: in files the pull request leaves alone every
    problem is old then, and ``base`` only needs to hold those of the others.
    """
    before = defaultdict(list)
    for problem in base:
        before[(problem.file, *problem.identity)].append(problem.size)
    new, old = [], []
    for problem in sorted(head, key=lambda found: found.line in changes.added.get(found.file, ())):
        if local and problem.file not in changes.files:
            old.append(problem)
            continue
        sizes = before[(changes.files.get(problem.file) or problem.file, *problem.identity)]
        as_big = [size for size in sizes if size >= problem.size]
        if as_big or (sizes and not changes.touch(problem)):
            sizes.remove(min(as_big) if as_big else max(sizes))
            old.append(problem)
        else:
            new.append(problem)

    def place(found):
        return found.file, found.line

    return sorted(new, key=place), sorted(old, key=place)


@dataclass
class Result:
    """What one check found in one run."""

    name: str
    title: str
    mode: str
    new: list
    old: list
    compared: bool
    error: str = ""

    @property
    def rejects(self):
        """Whether this result stops the pull request."""
        if self.error:
            return True
        counted = {"all": self.new + self.old, "new": self.new if self.compared else [], "report": []}[self.mode]
        return any(not (problem.hint or problem.known) for problem in counted)
