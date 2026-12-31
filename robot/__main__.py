"""
Look at every open pull request of the repository, tell its author what is wrong, and merge what is ready.

Runs after the checks, after a review, and when a pull request is opened or gets a label. It reads GitHub's data only and
never runs code of a pull request.
"""

import os
import sys
import time
from datetime import UTC, datetime

from .decide import MERGE, RUNNING, State, decide
from .github import GitHub, GitHubError
from .message import MARK, REVIEW, message

CHECKS = "pr-checks.yml"
JUST_NOW = 90  # seconds in which GitHub may still be starting the checks


def look_at(github, number, merges):
    """One pull request."""
    pull = _with_known_conflict(github, number)
    commit, author = pull["head"]["sha"], pull["user"]["login"]
    run = _newest_run(github, commit, pull)
    labels = tuple(label["name"] for label in pull["labels"])
    label_by = github.label_set_by(number, MERGE) if MERGE in labels else None
    everyone = github.reviews(number)
    state = State(
        author=author,
        author_is_admin=github.permission(author) == "admin",
        commit=commit,
        draft=pull["draft"],
        conflict=pull["mergeable"] is False,
        labels=labels,
        merge_label_by_admin=bool(label_by) and github.permission(label_by) == "admin",
        files=tuple(github.changed_files(number)),
        checks=_state_of(run),
        reviews=tuple(
            (
                review["user"]["login"],
                review["state"],
                review["commit_id"],
                review["author_association"] in ("OWNER", "MEMBER", "COLLABORATOR"),
            )
            for review in everyone
            if review["user"] and review["user"]["type"] != "Bot"
        ),
        conversations=github.open_conversations(number),
    )
    decision = decide(state)
    failed = run and state.checks not in ("success", "running", "action_required")
    text = message(
        decision,
        results=github.results(run["id"]) if run and state.checks != "running" else [],
        failed_jobs=github.failed_jobs(run["id"]) if failed else [],
        address=run["html_url"] if run else None,
        merges=merges,
    )
    _say(github, number, text)
    _review(github, number, commit, decision, everyone)
    if decision.merges and merges:
        github.merge(number, commit)
        return "merged"
    if decision.rejects:
        return "rejected"
    return " ".join(["waits:", *decision.waits_for, decision.by_hand or "for the merge button"])


def _with_known_conflict(github, number):
    """GitHub works out in the background whether there is a conflict; ask again until it knows."""
    for _ in range(6):
        pull = github.pull_request(number)
        if pull["mergeable"] is not None:
            break
        time.sleep(3)
    return pull


def _newest_run(github, commit, pull):
    """The newest run of the checks. After a push GitHub needs a moment to start them; without them nothing comes."""
    while True:
        runs = github.runs(commit, CHECKS)
        changed = datetime.fromisoformat(pull["updated_at"])
        if runs or pull["mergeable"] is False or (datetime.now(UTC) - changed).total_seconds() > JUST_NOW:
            return runs[0] if runs else None
        time.sleep(10)


def _state_of(run):
    if run is None:
        return "none"
    return run["conclusion"] if run["status"] == "completed" else "running"


def _say(github, number, text):
    """Keep one comment up to date instead of writing a new one each time."""
    ours = [row for row in github.comments(number) if row["user"]["type"] == "Bot" and MARK in row["body"]]
    if not ours:
        github.comment(number, text)
    elif ours[-1]["body"] != text:
        github.change_comment(ours[-1]["id"], text)


def _review(github, number, commit, decision, everyone):
    """Ask for changes while there are problems, and take that back once they are gone."""
    ours = [
        review
        for review in everyone
        if review["user"]
        and review["user"]["type"] == "Bot"
        and REVIEW in (review["body"] or "")
        and review["state"] == "CHANGES_REQUESTED"
    ]
    if decision.rejects and not ours:
        github.request_changes(number, commit, REVIEW)
    elif not decision.rejects and RUNNING not in decision.waits_for:
        for review in ours:
            github.dismiss(number, review["id"], "The problems are solved.")


def main():
    github = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    merges = os.environ.get("ROBOT_MERGES", "false") == "true"
    failed = False
    for pull in github.open_pull_requests():
        number = pull["number"]
        try:
            print(f"#{number} {look_at(github, number, merges)}")
        except GitHubError as error:
            failed = True
            print(f"::error::Pull request #{number}: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
