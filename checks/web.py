"""Scripts and style sheets: rules that point to bugs, and names that do not exist."""

import json

from .core import TOOLS, Problem, run

SCRIPTS = ("*.js", "*.jsx", "*.mjs", "*.cjs")
STYLES = ("*.css", "*.scss")
NAME_RULES = ("no-undef", "no-const-assign", "no-import-assign", "no-unused-labels")


def lint_scripts(repo):
    """Everything ESLint finds, except unknown names."""
    return [found for found in _eslint(repo, "lint") if found.rule not in NAME_RULES]


def unknown_names(repo):
    """Names a script uses that nothing defines."""
    return [found for found in _eslint(repo, "names") if found.rule in NAME_RULES]


def lint_styles(repo):
    """Style rules the browser ignores or that undo each other."""
    files = [path for path in repo.files(*STYLES) if ".min." not in path]
    return _ask(repo, "styles.mjs", files, "lint")


def _eslint(repo, check):
    files = [path for path in repo.files(*SCRIPTS) if ".min." not in path]
    return _ask(repo, "scripts.mjs", files, check)


def _ask(repo, program, files, check):
    unfinished = repo.settings.of("syntax", "jinja")
    if unfinished:
        files = [path for path in files if path not in set(repo.files(*unfinished))]
    if not files:
        return []
    question = {
        "root": str(repo.root),
        "files": files,
        "globals": repo.settings.of("names", "globals", []),
        "styles": repo.settings.of("lint", "styles", {}),
    }
    answer = json.loads(run(["node", TOOLS / "js" / program], stdin=json.dumps(question)))
    ignored = set(repo.settings.of(check, "ignore", []))
    return [
        Problem(row["file"], row["line"], row["rule"], row["message"], key=repo.line(row["file"], row["line"]))
        for row in answer
        if row["rule"] not in ignored
    ]
