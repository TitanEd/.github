"""Code that attackers could use: our own rules, Ruff's security rules, and the rules a repository adds itself."""

import json

from .core import TOOLS, Problem, fits, run
from .python import ruff

# Bandit's rules. Left out are those that cannot tell safe code apart from unsafe code: assert (S101), names that sound
# like a password (S105-S107, the secrets check looks for real ones), "except: pass" (S110, S112), opened addresses
# (S310, our own rule follows the address), random numbers (S311) and calls of other programs (S404, S603, S607).
RUFF = ["S"]
NOT_ASKED = {
    *("S101", "S105", "S106", "S107", "S110", "S112", "S308", "S310", "S311", "S404", "S603", "S607"),
}


def security(repo):
    """Unsafe Python and JavaScript."""
    yield from (found for found in ruff(repo, RUFF, "security") if found.rule not in NOT_ASKED)
    rules = [TOOLS / "semgrep" / name for name in ("python.yml", "javascript.yml")]
    own = repo.root / ".github" / "checks" / "rules.yml"
    yield from semgrep(repo, rules + [own] * own.is_file(), "security")


def semgrep(repo, rules, check):
    """Run Semgrep with rule files on our own files; tests may do what they like."""
    skipped = ["**/tests/**", "test_*.py", "*.test.js", "*.test.jsx", *repo.settings.of(check, "skip", [])]
    kinds = ("*.py", "*.js", "*.jsx", "*.mjs")
    files = [path for path in repo.files(*kinds) if ".min." not in path and not fits(path, skipped)]
    if not files:
        return
    options = ["--metrics", "off", "--disable-version-check", "--no-git-ignore", "--json", "--quiet", "--jobs", "4"]
    for folder in rules:
        options += ["--config", folder]
    answer = json.loads(run(["semgrep", "scan", *options, *files], cwd=repo.root, ok=(0, 1)))
    ignored = set(repo.settings.of(check, "ignore", []))
    for row in answer["results"]:
        name = row["check_id"].rsplit(".", 1)[-1]
        if name not in ignored:
            extra, line = row["extra"], row["start"]["line"]
            text = " ".join(extra["message"].split())
            fix = extra.get("metadata", {}).get("fix", "")
            hint = extra["severity"] == "INFO"
            yield Problem(row["path"], line, name, text, fix, key=repo.line(row["path"], line), hint=hint)
