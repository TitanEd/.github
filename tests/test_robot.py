"""The robot rejects, waits or merges, and says why."""

from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from robot.__main__ import look_at
from robot.decide import HOLD, MERGE, State, decide
from robot.github import GitHub
from robot.message import MARK, REVIEW, message

NOW = "abc"  # the latest commit


def state(**changes):
    """A pull request that is ready: green, and approved by somebody else."""
    ready = {
        "author": "team",
        "author_is_admin": False,
        "commit": NOW,
        "checks": "success",
        "reviews": (("second", "APPROVED", NOW, True),),
        "files": ("app/views.py",),
    }
    return State(**{**ready, **changes})


def test_green_and_approved_is_merged():
    assert decide(state()).merges


@pytest.mark.parametrize(
    ("changes", "rejects", "reason"),
    [
        ({"checks": "failure"}, True, "Correct the problems"),
        ({"checks": "cancelled"}, False, "Start them again"),
        ({"checks": "action_required"}, False, "allow the checks"),
        ({"checks": "none"}, True, "No checks ran"),
        ({"conflict": True, "checks": "none"}, True, "merge conflict"),
        ({"checks": "running"}, False, "still running"),
        ({"reviews": ()}, False, "second person"),
        ({"reviews": (("second", "APPROVED", "older", True),)}, False, "second person"),
        ({"reviews": (("team", "APPROVED", NOW, True),)}, False, "second person"),
        ({"reviews": (("stranger", "APPROVED", NOW, False),)}, False, "second person"),
        (
            {"reviews": (("second", "APPROVED", NOW, True), ("second", "CHANGES_REQUESTED", NOW, True))},
            False,
            "second asked for changes",
        ),
        (
            {"reviews": (("second", "APPROVED", NOW, True), ("third", "CHANGES_REQUESTED", NOW, True))},
            False,
            "third asked for changes",
        ),
        ({"conversations": 2}, False, "2 remarks"),
        ({"conversations": 1}, False, "/check"),
        ({"draft": True}, False, "draft"),
        ({"labels": (HOLD,)}, False, HOLD),
    ],
)
def test_what_stops_a_pull_request(changes, rejects, reason):
    decision = decide(state(**changes))
    assert not decision.merges
    assert decision.rejects is rejects
    assert reason in " ".join(decision.waits_for)


def test_changes_to_the_checks_are_merged_by_hand():
    decision = decide(state(files=("app/views.py", ".github/workflows/pr-checks.yml")))
    assert not decision.merges
    assert "by hand" in decision.by_hand


def test_approval_after_a_request_for_changes_counts():
    reviews = (("second", "CHANGES_REQUESTED", "older", True), ("second", "APPROVED", NOW, True))
    assert decide(state(reviews=reviews)).merges


def test_an_administrator_needs_no_approval_but_presses_the_button():
    decision = decide(state(author_is_admin=True, reviews=()))
    assert not decision.merges
    assert not decision.waits_for
    assert "✅" in message(decision, [], [], None)


def test_the_label_of_an_administrator_replaces_approval_and_button():
    labelled = {"labels": (MERGE,), "merge_label_by_admin": True, "reviews": ()}
    assert decide(state(author_is_admin=True, **labelled)).merges
    assert decide(state(**labelled)).merges
    assert not decide(state(labels=(MERGE,), reviews=())).merges


def result(**changes):
    problem = {
        "file": "a.py",
        "line": 3,
        "rule": "x",
        "message": "@property is wrong",
        "fix": "Do this.",
        "hint": False,
    }
    found = {"name": "names", "title": "Undefined names", "error": "", "new": [problem], "rejects": True}
    return {**found, **changes}


def test_message_names_file_line_and_fix():
    failed = [("Code", ["Undefined names", "Unit tests"]), ("PR gate", ["Everything above is green"])]
    text = message(decide(state(checks="failure")), [result()], failed, "x")
    assert MARK in text
    assert "`a.py:3`" in text
    assert "Do this." in text
    assert "@property" not in text  # nobody of that name is called
    assert "**Code** failed: Unit tests" in text
    assert "PR gate" not in text


def test_a_rejected_pull_request_is_not_offered_to_the_administrator():
    decision = decide(state(author_is_admin=True, checks="failure"))
    assert "You can merge it" not in message(decision, [], [], None)


def test_where_the_robot_does_not_merge_it_names_no_label():
    decision = decide(state(author_is_admin=True, files=(".github/checks.yml",)), merges=False)
    text = message(decision, [], [], None)
    assert not decision.merges
    assert "It can be merged." in text
    assert MERGE not in text


class FakeGitHub:
    """Stands in for GitHub and remembers what the robot did."""

    def __init__(self, conclusion="success", reviews=(), minutes_old=60, **pull):
        self.done = []
        self.conclusion = conclusion
        self.given = list(reviews)
        self.written = []
        changed = datetime.now(UTC) - timedelta(minutes=minutes_old)
        self.pull = {
            "head": {"sha": NOW},
            "user": {"login": "team"},
            "labels": [],
            "draft": False,
            "mergeable": True,
            "updated_at": changed.isoformat(),
            **pull,
        }

    def pull_request(self, number):
        return self.pull

    def runs(self, commit, workflow):
        if self.conclusion is None:
            return []
        return [{"id": 7, "status": "completed", "conclusion": self.conclusion, "html_url": "https://run"}]

    def results(self, run):
        return [result()] if self.conclusion == "failure" else []

    def failed_jobs(self, run):
        return [("Code", ["Undefined names"])]

    def label_set_by(self, number, label):
        return "boss"

    def permission(self, login):
        return "admin" if login == "boss" else "read"

    def changed_files(self, number):
        return ["app/views.py"]

    def reviews(self, number):
        return self.given

    def open_conversations(self, number):
        return 0

    def comments(self, number):
        return self.written

    def comment(self, number, text):
        self.done.append("comment")
        self.written.append({"id": 1, "body": text, "user": {"type": "Bot"}})

    def change_comment(self, comment, text):
        self.done.append("change comment")
        self.written[-1]["body"] = text

    def request_changes(self, number, commit, text):
        self.done.append("request changes")
        self.given.append(review("robot", "CHANGES_REQUESTED", kind="Bot", body=text))

    def dismiss(self, number, review, text):
        self.done.append("dismiss")

    def merge(self, number, commit):
        self.done.append(f"merge {commit}")


def review(login, opinion, kind="User", body=""):
    return {
        "id": 5,
        "user": {"login": login, "type": kind},
        "state": opinion,
        "commit_id": NOW,
        "author_association": "COLLABORATOR",
        "body": body,
    }


def test_problems_are_reported_once():
    github = FakeGitHub(conclusion="failure")
    assert look_at(github, 1, merges=True) == "rejected"
    assert github.done == ["comment", "request changes"]
    assert look_at(github, 1, merges=True) == "rejected"
    assert github.done == ["comment", "request changes"]  # nothing changed, so nothing is written again


def test_solved_problems_take_the_rejection_back():
    github = FakeGitHub(reviews=[review("robot", "CHANGES_REQUESTED", kind="Bot", body=REVIEW)])
    assert "second person" in look_at(github, 1, merges=True)
    assert github.done == ["comment", "dismiss"]


def test_ready_pull_request_is_merged_only_where_the_robot_may():
    assert look_at(FakeGitHub(reviews=[review("second", "APPROVED")]), 1, merges=True) == "merged"
    github = FakeGitHub(reviews=[review("second", "APPROVED")])
    assert "merge button" in look_at(github, 1, merges=False)
    assert github.done == ["comment"]


def test_a_new_pull_request_gets_time_to_start_its_checks(monkeypatch):
    github = FakeGitHub(conclusion=None, minutes_old=0)
    waited = []

    def sleep(seconds):
        waited.append(seconds)
        github.conclusion = "success"

    monkeypatch.setattr("robot.__main__.time.sleep", sleep)
    assert "second person" in look_at(github, 1, merges=True)
    assert waited == [10]


def test_a_branch_without_checks_is_refused():
    github = FakeGitHub(conclusion=None)
    assert look_at(github, 1, merges=True) == "rejected"
    assert "No checks ran" in github.written[0]["body"]


def test_a_skipped_run_says_nothing(monkeypatch):
    rows = [
        {"run_number": 1, "run_attempt": 1, "conclusion": "failure"},
        {"run_number": 2, "run_attempt": 1, "conclusion": "skipped"},
    ]
    github = GitHub("someone/something", "token")
    monkeypatch.setattr(github, "_all", lambda path, name: rows)
    assert [row["conclusion"] for row in github.runs(NOW, "pr-checks.yml")] == ["failure"]


def test_the_token_stays_with_github():
    """The results of a run are stored with somebody else."""

    class Elsewhere(BaseHTTPRequestHandler):
        """Leads to another address, and answers there with the token it got."""

        def do_GET(self):
            if self.path == "/github":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write((self.headers.get("Authorization") or "no token").encode())

        def log_message(self, *_arguments):
            """Quiet."""

    server = HTTPServer(("127.0.0.1", 0), Elsewhere)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        address = f"http://127.0.0.1:{server.server_port}/github"
        assert GitHub("someone/something", "token")._open("GET", address) == b"no token"
    finally:
        server.shutdown()
