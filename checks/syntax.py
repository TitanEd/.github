"""Every file must be readable by the program that loads it: Python, JSON, YAML, scripts, styles, templates and so on."""

import json
import re
import tomllib
import warnings
from pathlib import Path
from xml.etree import ElementTree

import yaml
from jinja2 import Environment, TemplateSyntaxError
from mako import codegen
from mako.exceptions import MakoException
from mako.lexer import Lexer

from .core import TOOLS, CheckError, Problem, fits, run

FIX = "Correct the line; the file cannot be loaded as it is."


def syntax(repo):
    """All files of the repository, each with its own reader."""
    readers = {
        "*.py": _python,
        "*.json": _json,
        "*.yml": _yaml,
        "*.yaml": _yaml,
        "*.toml": _toml,
        "*.svg": _xml,
        "*.xml": _xml,
        "*.html": _template,
    }
    # Files that a program fills in before they are used: only their own markers can be checked.
    patterns = repo.settings.of("syntax", "jinja")
    unfinished = set(repo.files(*patterns)) if patterns else set()
    ready = [path for path in repo.files() if path not in unfinished]
    for path in sorted(unfinished):
        if b"\0" not in (repo.root / path).read_bytes():  # not a picture or a font
            yield from _problems(path, _jinja(repo.read(path)))
    for path in ready:
        reader = readers.get(f"*{Path(path).suffix}")
        if fits(path, ["tsconfig*.json", "jsconfig*.json"]):
            reader = _json_with_remarks
        if reader:
            yield from _problems(path, reader(repo.read(path)))
    yield from _scripts_and_styles(repo, ready)
    yield from _shell(repo, ready)
    yield from _merge_leftovers(repo)


def _problems(path, found):
    return [Problem(path, line, "syntax", message, FIX) for line, message in found]


def _python(source):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            compile(source, "file", "exec", dont_inherit=True)
        except SyntaxError as error:
            yield error.lineno or 1, f"Python: {error.msg}"
        except ValueError as error:
            yield 1, f"Python: {error}"


def _json_with_remarks(source):
    """TypeScript allows remarks and a comma after the last entry in its settings."""
    source = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda match: match[1] or "", source, flags=re.DOTALL)
    return _json(re.sub(r",(\s*[}\]])", r"\1", source))


def _json(source):
    def no_twins(pairs):
        names = [name for name, _ in pairs]
        twins.extend(name for name in set(names) if names.count(name) > 1)
        return dict(pairs)

    twins = []
    try:
        json.loads(source.removeprefix("\ufeff"), object_pairs_hook=no_twins)
    except ValueError as error:
        yield getattr(error, "lineno", 1), f"JSON: {getattr(error, 'msg', error)}"
    for name in twins:
        places = [
            match.start() for match in re.finditer(re.escape(json.dumps(name, ensure_ascii=False)) + r"\s*:", source)
        ]
        line = source.count("\n", 0, places[-1]) + 1 if places else 1
        yield line, f"JSON: '{name[:60]}' is there twice; only the last one counts"


class _AnyTag(yaml.SafeLoader):
    """Reads YAML with tags of other programs, and reports a name that is there twice."""

    def construct_mapping(self, node, deep=False):
        names = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode) and key.value != "<<"]
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode) and names.count(key.value) > 1:
                raise yaml.MarkedYAMLError(problem=f"'{key.value}' is there twice", problem_mark=key.start_mark)
        return super().construct_mapping(node, deep)


_AnyTag.add_multi_constructor("", lambda loader, suffix, node: None)


def _yaml(source):
    try:
        for _ in yaml.load_all(source, Loader=_AnyTag):
            pass
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        yield (mark.line + 1 if mark else 1), f"YAML: {getattr(error, 'problem', None) or error}"


def _toml(source):
    try:
        tomllib.loads(source)
    except tomllib.TOMLDecodeError as error:
        line = re.search(r"line (\d+)", str(error))
        yield int(line[1]) if line else 1, f"TOML: {error}"


def _xml(source):
    try:
        ElementTree.fromstring(source.encode("utf-8"))
    except ElementTree.ParseError as error:
        yield error.position[0], f"XML: {error}"


def is_mako(source):
    """Whether the LMS reads this template with Mako. The others are Django templates or plain HTML."""
    if re.search(r"<%(page|namespace|inherit|include|block|def|!)|\$\{", source):
        return True
    return bool(re.search(r"<%|^\s*##", source, re.MULTILINE)) and not re.search(r"\{%\s*\w", source)


def _template(source):
    yield from _mako(source) if is_mako(source) else _django(source)


def _mako(source):
    try:
        node = Lexer(source, "file").parse()
        code = codegen.compile(node, "file", "file", default_filters=["str"])
        compile(code, "file", "exec", dont_inherit=True)
    except MakoException as error:
        yield getattr(error, "lineno", 1) or 1, f"template: {str(error).split(' in file')[0][:200]}"
    except SyntaxError as error:
        yield 1, f"template: {error.msg} ({(error.text or '').strip()[:80]})"


# Template tags that must be closed.
BLOCKS = {
    "autoescape",
    "block",
    "blocktrans",
    "blocktranslate",
    "cache",
    "comment",
    "filter",
    "for",
    "if",
    "ifchanged",
    "language",
    "localize",
    "localtime",
    "spaceless",
    "verbatim",
    "with",
}


def _django(source):
    waiting = []
    skip_to = None
    for match in re.finditer(r"\{%-?\s*(\w+)(.*?)-?%\}", source, re.DOTALL):
        tag, line = match[1], source.count("\n", 0, match.start()) + 1
        if skip_to:
            if tag != skip_to:
                continue
            skip_to = None
        if tag in BLOCKS:
            waiting.append((tag, line))
            if tag in ("comment", "verbatim"):
                skip_to = f"end{tag}"
        elif tag.startswith("end") and tag[3:] in BLOCKS:
            if not waiting or waiting[-1][0] != tag[3:]:
                open_tag = (
                    f"the open '{waiting[-1][0]}' of line {waiting[-1][1]}" if waiting else "nothing that is open"
                )
                yield line, f"template: '{tag}' does not fit {open_tag}"
                return
            waiting.pop()
    for tag, line in waiting:
        yield line, f"template: '{tag}' is never closed"


def _jinja(source):
    try:
        Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"]).parse(source)
    except TemplateSyntaxError as error:
        yield error.lineno, f"template: {error.message}"


def _scripts_and_styles(repo, ready):
    kinds = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".css", ".scss")
    files = [path for path in ready if path.endswith(kinds) and not path.endswith((".min.js", ".min.css"))]
    if not files:
        return []
    answer = run(["node", TOOLS / "js" / "parse.mjs"], stdin=json.dumps({"root": str(repo.root), "files": files}))
    return [Problem(found["file"], found["line"], "syntax", found["message"], FIX) for found in json.loads(answer)]


def _shell(repo, ready):
    for path in ready:
        if path.endswith(".sh"):
            try:
                run(["bash", "-n", repo.root / path])
            except CheckError as error:
                line = re.search(r"line (\d+): (.*)", str(error))
                yield Problem(path, int(line[1]) if line else 1, "syntax", f"shell: {line[2] if line else error}", FIX)


def _merge_leftovers(repo):
    """Lines Git leaves in a file when two versions could not be merged."""
    for path in repo.files(
        "*.py", "*.js", "*.jsx", "*.css", "*.scss", "*.html", "*.md", "*.rst", "*.po", "*.yml", "*.json"
    ):
        for number, line in enumerate(repo.read(path).splitlines(), 1):
            if re.match(r"(<<<<<<< |>>>>>>> )\S", line):
                yield Problem(path, number, "syntax", "left over from a merge conflict", "Decide for one version.")
                break
