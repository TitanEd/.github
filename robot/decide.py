"""What the robot thinks of one pull request. No calls to GitHub here: everything it needs is passed in."""

from dataclasses import dataclass, field

HOLD = "hold"
MERGE = "merge when ready"
RUNNING = "The checks are still running."
CONFLICT = "The branch has a merge conflict. GitHub runs no checks until it is resolved."
PROBLEMS = "Correct the problems below and push again."
NO_CHECKS = (
    "No checks ran for the latest commit. The branch you merge into may not have them: choose the current release "
    "branch, or push again."
)
# What the state of the checks means for the author, and whether it rejects the pull request.
CHECKS = {
    "success": ("", False),
    "running": (RUNNING, False),
    "none": (NO_CHECKS, True),
    "action_required": ("An administrator has to allow the checks to run: “Approve workflows to run” below.", False),
    "cancelled": ("The checks were stopped before they were done. Start them again in the tab “Checks”.", False),
}
# Only an administrator merges changes to the checks themselves.
PROTECTED = (".github/",)


@dataclass
class State:
    """Everything the robot knows about a pull request."""

    author: str
    author_is_admin: bool
    commit: str
    draft: bool = False
    conflict: bool = False
    labels: tuple = ()
    merge_label_by_admin: bool = False
    files: tuple = ()
    # The newest run of the checks for this commit: "none", "running", "success", "action_required" (somebody has to
    # allow it), "cancelled" or something else that failed.
    checks: str = "none"
    # Reviews of people, oldest first: login, state, commit, whether they belong to the repository.
    reviews: tuple = ()
    conversations: int = 0


@dataclass
class Decision:
    """What the robot does, and what is still missing."""

    rejects: bool = False
    merges: bool = False
    waits_for: list = field(default_factory=list)
    by_hand: str = ""  # why a person has to press the merge button


def decide(state, merges=True):
    """Reject, merge or wait. ``merges``: the robot may merge in this repository."""
    decision = Decision()
    missing = decision.waits_for
    if state.conflict:
        text, decision.rejects = CONFLICT, True
    else:
        text, decision.rejects = CHECKS.get(state.checks, (PROBLEMS, True))
    if text:
        missing.append(text)

    approved, objections = _opinions(state)
    if objections:
        missing.append(f"{', '.join(objections)} asked for changes.")
    if state.conversations:
        count = state.conversations
        missing.append(
            f"{count} remark{'s' if count > 1 else ''} beside the code must be answered and resolved. "
            "Then write a comment with the one word /check."
        )
    if not approved and not state.author_is_admin and not state.merge_label_by_admin:
        missing.append("A second person must approve the latest commit.")
    if state.draft:
        missing.append("It is a draft.")
    if HOLD in state.labels:
        missing.append(f"It has the label “{HOLD}”.")
    if not merges:
        return decision
    if any(name.startswith(PROTECTED) for name in state.files):
        decision.by_hand = "It changes files in .github, where the checks are: an administrator merges it by hand."
    elif state.author_is_admin and not state.merge_label_by_admin:
        decision.by_hand = f"You can merge it. With the label “{MERGE}” the robot does it."
    decision.merges = not missing and not decision.by_hand
    return decision


def _opinions(state):
    """Whether somebody else approved the latest commit, and who still asks for changes."""
    latest = {}
    for login, opinion, commit, belongs in state.reviews:
        if login != state.author and belongs and opinion in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login] = (opinion, commit)
    approved = any(opinion == "APPROVED" and commit == state.commit for opinion, commit in latest.values())
    return approved, sorted(login for login, (opinion, _) in latest.items() if opinion == "CHANGES_REQUESTED")
