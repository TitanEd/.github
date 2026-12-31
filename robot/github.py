"""The part of GitHub's API the robot uses. Python's own library only."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request
import zipfile


class GitHubError(Exception):
    """GitHub refused a request."""

    def __init__(self, code, message):
        super().__init__(f"GitHub answered {code}: {message}")
        self.code = code


class _WithoutToken(urllib.request.HTTPRedirectHandler):
    """GitHub keeps the results of a run with somebody else and leads there. That place must not get the token."""

    def redirect_request(self, *arguments):
        request = super().redirect_request(*arguments)
        if request is not None:
            request.remove_header("Authorization")
        return request


class GitHub:
    """One repository on GitHub."""

    def __init__(self, repository, token, api="https://api.github.com"):
        self.repository = repository
        self.api = api
        self.token = token
        self.opener = urllib.request.build_opener(_WithoutToken)

    def _open(self, method, address, data=None):
        request = urllib.request.Request(
            address,
            method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with self.opener.open(request, timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as error:
            raise GitHubError(error.code, error.read().decode(errors="replace")[:500]) from error

    def _call(self, method, path, data=None):
        answer = self._open(method, f"{self.api}/repos/{self.repository}{path}", data)
        return json.loads(answer) if answer else None

    def _all(self, path, name=None):
        """Every page of a list."""
        found, page = [], 1
        while True:
            answer = self._call("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            rows = answer[name] if name else answer
            found += rows
            if len(rows) < 100:
                return found
            page += 1

    def open_pull_requests(self):
        return self._all("/pulls?state=open")

    def pull_request(self, number):
        return self._call("GET", f"/pulls/{number}")

    def changed_files(self, number):
        rows = self._all(f"/pulls/{number}/files")
        return [name for row in rows for name in (row["filename"], row.get("previous_filename")) if name]

    def reviews(self, number):
        return self._all(f"/pulls/{number}/reviews")

    def comments(self, number):
        return self._all(f"/issues/{number}/comments")

    def permission(self, login):
        """admin, write, read or none. Maintain counts as write, and triage as read."""
        try:
            return self._call("GET", f"/collaborators/{login}/permission")["permission"]
        except GitHubError as error:
            if error.code == 404:
                return "none"
            raise

    def label_set_by(self, number, label):
        """Who set the label last."""
        events = [row for row in self._all(f"/issues/{number}/events") if row["event"] == "labeled"]
        names = [row["actor"]["login"] for row in events if row["label"]["name"] == label and row["actor"]]
        return names[-1] if names else None

    def runs(self, commit, workflow):
        """The runs of one workflow for a commit, the newest first. A skipped run says nothing (a new title, for example)."""
        path = f"/actions/workflows/{urllib.parse.quote(workflow)}/runs?head_sha={commit}&event=pull_request"
        try:
            rows = self._all(path, "workflow_runs")
        except GitHubError as error:
            if error.code == 404:
                return []
            raise
        rows = [row for row in rows if row["conclusion"] != "skipped"]
        return sorted(rows, key=lambda row: (row["run_number"], row["run_attempt"]), reverse=True)

    def results(self, run):
        """What the checks of a run found: the files they left as artifacts."""
        found = []
        for artifact in self._all(f"/actions/runs/{run}/artifacts", "artifacts"):
            if artifact["name"].startswith("results") and not artifact["expired"]:
                with zipfile.ZipFile(io.BytesIO(self._open("GET", artifact["archive_download_url"]))) as archive:
                    names = [name for name in archive.namelist() if name.endswith(".json")]
                    found += [json.loads(archive.read(name)) for name in names]
        return found

    def failed_jobs(self, run):
        rows = self._all(f"/actions/runs/{run}/jobs?filter=latest", "jobs")
        return [
            (row["name"], [step["name"] for step in row.get("steps", []) if step["conclusion"] == "failure"])
            for row in rows
            if row["conclusion"] not in ("success", "skipped", "neutral")
        ]

    def open_conversations(self, number):
        """How many remarks beside the code nobody has marked as resolved."""
        owner, name = self.repository.split("/")
        query = """query($owner: String!, $name: String!, $number: Int!) {
            repository(owner: $owner, name: $name) { pullRequest(number: $number) {
                reviewThreads(first: 100) { nodes { isResolved } } } } }"""
        question = {"query": query, "variables": {"owner": owner, "name": name, "number": number}}
        answer = json.loads(self._open("POST", f"{self.api}/graphql", question))
        if answer.get("errors"):
            raise GitHubError(200, json.dumps(answer["errors"])[:300])
        threads = answer["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
        return sum(not thread["isResolved"] for thread in threads)

    def comment(self, number, text):
        self._call("POST", f"/issues/{number}/comments", {"body": text})

    def change_comment(self, comment, text):
        self._call("PATCH", f"/issues/comments/{comment}", {"body": text})

    def request_changes(self, number, commit, text):
        self._call("POST", f"/pulls/{number}/reviews", {"event": "REQUEST_CHANGES", "body": text, "commit_id": commit})

    def dismiss(self, number, review, text):
        self._call("PUT", f"/pulls/{number}/reviews/{review}/dismissals", {"message": text, "event": "DISMISS"})

    def merge(self, number, commit):
        """Merge exactly this commit; GitHub refuses when somebody has pushed another one meanwhile."""
        self._call("PUT", f"/pulls/{number}/merge", {"sha": commit, "merge_method": "merge"})
