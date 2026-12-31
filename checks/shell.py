"""ShellCheck: scripts that break when a name has a space, a value is empty or a command fails."""

import json

from .core import Problem, run

# A file it cannot follow, and a script without its first line: neither says that something is wrong.
NOT_ASKED = "SC1091,SC2148"


def lint_shell(repo):
    """What ShellCheck says about our shell scripts."""
    files = repo.files("*.sh", "*.bash")
    unfinished = repo.settings.of("syntax", "jinja")
    if unfinished:
        files = [path for path in files if path not in set(repo.files(*unfinished))]
    if not files:
        return []
    options = ["--format", "json1", "--severity", "info", "--exclude", NOT_ASKED]
    answer = json.loads(run(["shellcheck", *options, *files], cwd=repo.root, ok=(0, 1)))
    return [
        Problem(
            row["file"],
            row["line"],
            f"SC{row['code']}",
            row["message"],
            f"See https://www.shellcheck.net/wiki/SC{row['code']}",
            key=repo.line(row["file"], row["line"]),
        )
        for row in answer["comments"]
        if f"SC{row['code']}" not in repo.settings.of("lint", "ignore", [])
    ]
