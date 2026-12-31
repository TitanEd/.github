"""How a result is shown: in the log, beside the changed lines, on the summary page and in a file for the robot."""

import json
import os
from dataclasses import asdict
from pathlib import Path

SHOWN = 10  # GitHub shows ten remarks of a step beside the code


def show(result, out=None):
    """Print the result and leave it for the steps that follow."""
    if result.error:
        print(f"This check could not run: {result.error}")
    _list("New problems" if result.compared else "Problems", [found for found in result.new if not found.hint])
    _list("Please have a look (these do not reject the pull request)", [found for found in result.new if found.hint])
    if result.old:
        print(f"::group::{_number(result.old)} from before")
        _lines(result.old[:400])
        print("::endgroup::")
    if not (result.error or result.new):
        found = f"{_number(result.old)}." if result.old else "Nothing found."
        print("Nothing new." if result.compared else found)
    if os.environ.get("GITHUB_ACTIONS"):
        _beside_the_code(result)
        _on_the_summary(result)
    if out:
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
        data = {**asdict(result), "rejects": result.rejects, "old": len(result.old), "new": _rows(result.new[:60])}
        (folder / f"{result.name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _number(problems):
    return f"{len(problems)} problem{'' if len(problems) == 1 else 's'}"


def _rows(problems):
    return [{name: value for name, value in asdict(found).items() if name != "key"} for found in problems]


def _list(title, problems):
    if problems:
        print(f"{title}: {len(problems)}")
        _lines(problems[:400])


def _lines(problems):
    for found in problems:
        print(f"  {found.file}:{found.line}  {found.message}  [{found.rule}]")
        if found.fix:
            print(f"      {found.fix}")


def _beside_the_code(result):
    kind = "error" if result.rejects else "warning"
    for found in sorted(result.new, key=lambda one: one.hint)[:SHOWN]:
        text = _escape(f"{found.message}\n{found.fix}".strip())
        level = "notice" if found.hint else kind
        print(
            f"::{level} file={_escape(found.file, True)},line={found.line},title={_escape(result.title, True)}::{text}"
        )
    if result.error:
        print(f"::error title={_escape(result.title, True)}::{_escape('This check could not run: ' + result.error)}")


def _escape(text, attribute=False):
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if attribute else text


def _on_the_summary(result):
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if not page:
        return
    sign = "❌" if result.rejects else "✅"
    counted = [found for found in result.new if not found.hint]
    said = "could not run" if result.error else f"{len(counted)} {'new' if result.compared else 'found'}"
    rows = [f"### {sign} {result.title}: {said}, {len(result.old)} older", ""]
    if result.error:
        rows += [result.error, ""]
    if result.new:
        rows += ["| Where | What | How to fix it |", "| --- | --- | --- |"]
        rows += [
            f"| `{found.file}:{found.line}` | {_cell(found.message)} | {_cell(found.fix)} |"
            for found in result.new[:50]
        ]
        rows += [""]
    with open(page, "a", encoding="utf-8") as summary:
        summary.write("\n".join(rows) + "\n")


def _cell(text):
    return text.replace("|", "\\|").replace("\n", " ")
