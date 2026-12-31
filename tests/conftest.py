"""A small Git repository with a version before and a version with the pull request."""

import subprocess

import pytest


class TwoVersions:
    """Writes files, and commits them as the version before or the version with the pull request."""

    def __init__(self, folder):
        self.head = folder / "head"
        self.base = folder / "base"
        self.head.mkdir()
        self._git("init", "-q", "-b", "main")

    def _git(self, *arguments):
        who = ["-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *who, *arguments], cwd=self.head, check=True, capture_output=True)

    def before(self, **files):
        """The files of the version before the pull request. Two underscores in a name stand for a slash."""
        self._commit(files)
        self._git("worktree", "add", "--detach", str(self.base), "HEAD")

    def after(self, remove=(), **files):
        """What the pull request changes."""
        for name in remove:
            (self.head / name).unlink()
        self._commit(files)

    def _commit(self, files):
        for name, text in files.items():
            path = self.head / name.replace("__", "/").replace("_dot_", ".").replace("_dash_", "-")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", "change")


@pytest.fixture
def versions(tmp_path):
    """See ``TwoVersions``."""
    return TwoVersions(tmp_path)
