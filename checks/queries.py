"""Places where the number of database queries grows with the data. The tests count the real queries."""

from .core import TOOLS, fits
from .security import semgrep

# These run once, by hand or when a server is set up.
RARE = ("**/management/commands/**", "**/migrations/**", "**/demo/**", "*_shell.py")


def queries(repo):
    """Our Semgrep rules for the database."""
    found = semgrep(repo, [TOOLS / "semgrep" / "queries.yml"], "queries")
    return [problem for problem in found if not fits(problem.file, RARE)]
