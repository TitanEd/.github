"""HTML of the templates: slips inside a tag, and things some readers cannot use."""

import itertools
import json
import re

from .core import TOOLS, Problem, run
from .syntax import is_mako
from .templates import without_remarks


def html(repo):
    """Mistakes the browser has to guess at."""
    pages = {path: plain(repo.read(path)) for path in repo.files("*.html")}
    unfinished = repo.settings.of("syntax", "jinja")
    for path in repo.files(*unfinished) if unfinished else ():
        pages.pop(path, None)
    question = {"pages": [{"file": path, "text": text} for path, text in pages.items()]}
    for row in json.loads(run(["node", TOOLS / "js" / "html.mjs"], stdin=json.dumps(question))):
        path, line = row["file"], row["line"]
        yield Problem(path, line, row["rule"], row["message"], "Correct the tag.", key=repo.line(path, line))
    for path, text in pages.items():
        for match in re.finditer(r"<img\b[^>]*>", text):
            if not re.search(r"\balt\s*=|\brole\s*=\s*.presentation", match[0]):
                line = text.count("\n", 0, match.start()) + 1
                message = "The picture has no text for people who cannot see it."
                fix = 'Add alt="…"; alt="" when it is only decoration.'
                yield Problem(path, line, "picture-without-text", message, fix, key=repo.line(path, line))


# A command of the template: {% … %} of Django, or a line that starts with % in Mako.
DJANGO_COMMAND = re.compile(r"\{%-?\s*(?P<word>\w+).*?%\}", re.DOTALL)
MAKO_COMMAND = re.compile(r"^[ \t]*%(?!%)[ \t]*(?P<word>\w+).*$", re.MULTILINE)


def plain(source):
    """
    The template as the browser would get it: commands are gone, and each value has become the word ``tplvalue`` with a
    number. The lines stay the same.
    """
    source = re.sub(r"\{%\s*comment\b.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", _empty, source, flags=re.DOTALL)
    numbers = itertools.count()

    def value(match):
        return f"tplvalue{next(numbers)}{_empty(match)}"

    if is_mako(source):
        source = re.sub(r"<%text>.*?</%text>", _empty, without_remarks(source), flags=re.DOTALL)
        source = re.sub(r"<%!?\s.*?%>|</?%[\w:.]+(?:[^>'\"]|'[^']*'|\"[^\"]*\")*>", _empty, source, flags=re.DOTALL)
        return _without_commands(_values(source, numbers), MAKO_COMMAND)
    return _without_commands(re.sub(r"\{\{.*?\}\}", value, source, flags=re.DOTALL), DJANGO_COMMAND)


def _empty(match):
    return "\n" * match[0].count("\n")


def _without_commands(source, command):
    """
    Take the commands out. Of an "if … else …" inside a tag only the first half stays, else the tag would have the
    attributes of both.
    """
    parts, position, choices = [], 0, []
    inside, dropping = False, 0  # inside a tag; the depth of the "if" whose other half is being dropped
    for match in command.finditer(source):
        text = source[position : match.start()]
        position = match.end()
        if dropping:
            parts.append("\n" * text.count("\n"))
        else:
            parts.append(text)
            for sign in re.findall(r"[<>]", text):
                inside = sign == "<"
        parts.append(_empty(match))
        word = match["word"]
        if word == "if":
            choices.append(inside)
        elif word in ("else", "elif") and choices and choices[-1] and not dropping:
            dropping = len(choices)
        elif word == "endif" and choices:
            if dropping == len(choices):
                dropping = 0
            choices.pop()
    return "".join([*parts, source[position:]])


def _values(source, numbers):
    """Replace ``${…}``, which may hold brackets and quotes of its own."""
    parts, position = [], 0
    while (start := source.find("${", position)) >= 0:
        depth, end, quote = 1, start + 2, ""
        while end < len(source) and depth:
            sign = source[end]
            if quote:
                quote = "" if sign == quote and source[end - 1] != "\\" else quote
            elif sign in "'\"":
                quote = sign
            else:
                depth += {"{": 1, "}": -1}.get(sign, 0)
            end += 1
        parts += [source[position:start], f"tplvalue{next(numbers)}", "\n" * source.count("\n", start, end)]
        position = end
    return "".join([*parts, source[position:]])
