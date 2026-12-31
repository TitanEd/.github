"""Templates: values written into a page without being cleaned, and database queries inside a template."""

import os
import re
import sys
from pathlib import Path

from .core import CheckError, Problem
from .syntax import is_mako

FIXES = {
    "mako-missing-default": 'Add <%page expression_filter="h"/> at the top.',
    "mako-invalid-html-filter": "The page filter does this already: write ${value}, or HTML() for text that is HTML.",
    "mako-invalid-js-filter": "Write ${value | n, dump_js_escaped_json} or ${value | n, js_escaped_string}.",
    "mako-js-html-string": "Build the HTML with HtmlUtils, or set the text with .text().",
    "javascript-concat-html": "Build the HTML with HtmlUtils.interpolateHtml(), or set the text with .text().",
    "javascript-jquery-append": "Use HtmlUtils.append(), or clean the value first.",
    "javascript-jquery-html": "Use HtmlUtils.setHtml(), or .text() for plain text.",
    "javascript-jquery-insertion": "Use HtmlUtils, or clean the value first.",
    "django-trans-missing-escape": "Write {% filter force_escape %}{% trans '…' %}{% endfilter %}.",
    "django-blocktrans-missing-escape-filter": "Put the block inside {% filter force_escape %} … {% endfilter %}.",
}


# The scripts of a React app: they have no jQuery, and FormData, for one, has an append() of its own.
MODULE = re.compile(r"^(?:import\b.*['\"]|export\b)", re.MULTILINE)


def template_safety(repo):
    """The rules Open edX uses for its own templates (scripts/xsslint of the platform)."""
    linters = _linters()
    for path in repo.files("*.html", "*.js", "*.underscore"):
        if ".min." in path:
            continue
        full = repo.root / path
        is_module = path.endswith(".js") and MODULE.search(repo.read(path))
        for linter in linters:
            for found in linter.process_file(str(full.parent), full.name).violations:
                rule, line = found.rule.rule_id, getattr(found, "start_line", 1) or 1
                if found.is_disabled or (is_module and rule.startswith("javascript-jquery-")):
                    continue
                yield Problem(
                    path, line, rule, _reason(rule), FIXES.get(rule, "Clean the value."), key=repo.line(path, line)
                )


def _reason(rule):
    if rule == "mako-missing-default":
        return "The page has no general filter: every value it shows can bring HTML and scripts with it."
    return f"A value gets into the page without being cleaned ({rule})."


def _linters():
    folder = Path(os.environ.get("PLATFORM", "")) / "scripts"
    if not (folder / "xsslint").is_dir():
        raise CheckError("The platform's source is missing (PLATFORM names its folder).")
    for path in (folder / "xsslint", folder.parent):
        if str(path) not in sys.path:
            sys.path.append(str(path))
    from scripts.xsslint_config import LINTERS  # pylint: disable=import-error,import-outside-toplevel

    return [linter for linter in LINTERS if type(linter).__name__ != "PythonLinter"]


QUERY = re.compile(r"\b(\w+)\.objects\.(\w+)\(")


def template_queries(repo):
    """Templates get their data from a view. A query in a template is hard to find and often runs once per row."""
    for path in repo.files("*.html"):
        source = without_remarks(repo.read(path))
        if not is_mako(source):
            continue
        for match in QUERY.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            text = f"The template asks the database itself ({match[1]}.objects.{match[2]})."
            yield Problem(
                path, line, "query-in-a-template", text, "Read the data in the view.", key=repo.line(path, line)
            )


def without_remarks(source):
    """The template without its remarks; the line numbers stay the same."""
    source = re.sub(r"<%doc>.*?</%doc>", lambda match: "\n" * match[0].count("\n"), source, flags=re.DOTALL)
    return re.sub(r"^\s*##.*$", "", source, flags=re.MULTILINE)
