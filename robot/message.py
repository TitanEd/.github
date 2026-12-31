"""The comment the robot keeps up to date on a pull request."""

import re

MARK = "<!-- titaned-checks -->"
REVIEW = "The checks found problems. The comment of the robot lists them, with the file, the line and how to fix each."
GATE = "PR gate"  # the job that only sums up the others
SHOWN = 15  # problems per check


def message(decision, results, failed_jobs, address):
    """What the author has to know, the most urgent first."""
    if decision.rejects:
        title = "❌ This pull request cannot be merged yet"
    elif decision.waits_for:
        title = "⏳ Not ready yet"
    else:
        title = "✅ Everything is fine"
    rows = [MARK, f"### {title}", ""]
    rows += [f"- {text}" for text in decision.waits_for]
    if decision.by_hand and not decision.rejects:
        rows.append(f"- {decision.by_hand}" if decision.waits_for else decision.by_hand)
    elif not decision.waits_for:
        rows.append("The robot merges it now." if decision.merges else "It can be merged.")
    rows.append("")
    for result in sorted((found for found in results if found["rejects"]), key=lambda found: found["title"]):
        rows += _problems(result)
    shown = {result["title"] for result in results if result["rejects"]}
    for job, steps in failed_jobs:
        if job == GATE:
            continue
        others = [step for step in steps if step not in shown]
        if others or not steps:
            rows.append(f"- **{job}** failed{': ' + ', '.join(others) if others else ''}. Its log says why.")
    hints = [(result, found) for result in results for found in result["new"] if found["hint"]]
    if hints:
        rows += ["", "<details><summary>Please have a look (this does not stop the pull request)</summary>", ""]
        rows += [_row(found) for _, found in hints[:SHOWN]]
        rows += ["", "</details>"]
    if address:
        rows += ["", f"[All results]({address})"]
    return "\n".join(rows)[:60000]


def _row(found):
    return f"- `{found['file']}:{found['line']}` {_calm(found['message'])}"


def _calm(text):
    """Python's "@property" must not call a GitHub user of that name."""
    return re.sub(r"@(?=\w)", "@\u200b", text)


def _problems(result):
    rows = [f"#### {result['title']}", ""]
    if result["error"]:
        return [*rows, f"The check could not run: {result['error']}", ""]
    counted = [found for found in result["new"] if not found["hint"]]
    if not counted:
        return [*rows, "The repository must have no problem of this kind; see the results.", ""]
    for found in counted[:SHOWN]:
        rows.append(_row(found))
        if found["fix"]:
            rows.append(f"  _{_calm(found['fix'])}_")
    if len(counted) > SHOWN:
        rows.append(f"- … and {len(counted) - SHOWN} more")
    return [*rows, ""]
