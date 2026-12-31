"""Every text has its translations, and each translation fits its text."""

import contextlib
import io
import json
import os
import re
from collections import Counter
from pathlib import Path

import polib
from babel.messages.extract import extract
from django.utils.translation.template import templatize

from .core import TOOLS, CheckError, Problem, fits, run
from .html import plain
from .syntax import is_mako

LANGUAGES = {"hi": "Hindi", "ar": "Arabic", "es_419": "Spanish"}
KEYWORDS = {
    **{name: None for name in ("_", "gettext", "gettext_lazy", "gettext_noop", "N_")},
    **{name: (1, 2) for name in ("ngettext", "ngettext_lazy")},
    **{name: ((1, "c"), 2) for name in ("pgettext", "pgettext_lazy")},
}
# gettext("…"), ngettext("…", "…", 2) and pgettext("…", "…") in a script. Babel's own reader of scripts stops without
# a word at some regular expressions, and misses every text after them.
IN_SCRIPT = re.compile(
    r"""\b(?P<name>n|p|np|)gettext\(\s*(?P<one>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')"""
    r"""(?:\s*,\s*(?P<two>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'))?"""
)
PERCENT = re.compile(r"%\(\w+\)[sdf]|%[sd](?![\w%])")
BRACES = re.compile(r"\{\w*\}")
TAG = re.compile(
    r"</?(a|abbr|b|br|button|code|div|em|h[1-6]|hr|i|img|input|label|li|ol|p|pre|small|span|strong|sub|sup|table|tbody"
    r"|td|th|thead|tr|u|ul)\b[^>]*>",
    re.IGNORECASE,
)
END_OF_SENTENCE = ".,;:!?…،؛؟।\u200e\u200f"
FOREIGN = re.compile(r"""https?://[^\s"'<>)]+|javascript:|<script\b|\bon[a-z]+\s*=""", re.IGNORECASE)


def translations(repo):
    """The texts of the code against the catalogs named in the settings."""
    for part in repo.settings.of("translations", "gettext", []):
        yield from _gettext(repo, part)
    for part in repo.settings.of("translations", "messages", []):
        yield from _messages(repo, part)


# Python code and templates: gettext catalogs.


def _gettext(repo, part):
    """
    ``part``: the folders of the ``catalogs``, and the files ``only`` / ``skip`` whose texts belong there; with ``domain:
    djangojs`` the texts of scripts. The folders may be in another ``repository``. A text must be in one of them.
    """
    folders = _places(part, "catalogs")
    domain = part.get("domain", "django")
    files = {
        name: [f"{folder}/{language}/LC_MESSAGES/{domain}.po" for folder in folders]
        for language, name in LANGUAGES.items()
    }
    catalogs = {name: [read_catalog(repo, file) for file in one] for name, one in files.items()}
    kinds, read = (
        (("*.js", "*.html"), texts_of_script) if domain == "djangojs" else (("*.py", "*.html", "*.txt"), texts_of)
    )
    for path in repo.files(*kinds, inside=part.get("only")):
        if fits(path, ["**/tests/**", "test_*.py", *part.get("skip", [])]):
            continue
        for line, context, text in read(repo.root / path):
            entries = {name: [catalog.get((context, text)) for catalog in one] for name, one in catalogs.items()}
            missing = [name for name, found in entries.items() if not any(is_translated(entry) for entry in found)]
            if missing:
                fix = f"Add the translation to {_where(part, 'catalogs')}."
                if re.search(r"""\bf["']""", repo.line(path, line)):
                    fix += " The tools that collect the texts do not look inside an f-string: take the text out of it."
                yield without_translation(path, line, text, missing, fix)
    if "repository" not in part:
        for name, one in catalogs.items():
            for file, catalog in zip(files[name], one, strict=True):
                yield from misfits(file, catalog.values(), name)


def _places(part, key):
    """The folders of the setting. $NAME in them stands for a variable that holds the place of another repository."""
    folders = part[key] if isinstance(part[key], list) else [part[key]]
    return [os.path.expandvars(folder) for folder in folders]


def _where(part, key):
    """The first of the folders, for people."""
    first = part[key][0] if isinstance(part[key], list) else part[key]
    where = re.sub(r"^\$\w+/", "", first)
    return f"{where} of {part['repository']}, and merge that first" if "repository" in part else where


def read_catalog(repo, path):
    """The entries of a catalog by context and text."""
    try:
        entries = polib.pofile(str(repo.root / path), check_for_duplicates=False)
    except OSError as error:
        raise CheckError(f"{path} cannot be read: {error}") from error
    return {(entry.msgctxt, entry.msgid): entry for entry in entries if not entry.obsolete}


def is_translated(entry):
    """Whether the entry exists and all its plural forms are filled in."""
    return bool(entry) and entry.translated()


def texts_of(path):
    """(line, context, text) of every text a Python file or a template marks for translation."""
    source = path.read_text(encoding="utf-8", errors="replace")
    kind = "python" if path.suffix == ".py" else "mako" if is_mako(source) else "django"
    if kind == "django":
        # The way "makemessages" reads templates: the marked texts turn into calls, everything else into "XXX".
        source, kind = "\n".join(line.strip() for line in templatize(source).split("\n")), "python"
    # Babel warns about _(f"…"); the check for texts reports those.
    with contextlib.redirect_stderr(io.StringIO()):
        found = extract(kind, io.BytesIO(source.encode()), keywords=KEYWORDS, options={"input_encoding": "utf-8"})
        for line, texts, _, context in found:
            text = texts[0] if isinstance(texts, tuple) else texts
            if text:
                yield line, context, text


def texts_of_script(path):
    """The same for a script, or for the scripts in a template."""
    source = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix != ".js":
        source = plain(source)
    for match in IN_SCRIPT.finditer(source):
        texts = [re.sub(r"\\(['\"\\])", r"\1", text[1:-1]) for text in match.group("one", "two") if text]
        context = texts.pop(0) if match["name"] in {"p", "np"} else None
        if texts and texts[0]:
            yield source.count("\n", 0, match.start()) + 1, context, texts[0]


def without_translation(path, line, text, languages, fix):
    """The problem of a text somebody will read in English."""
    said = f"“{shorten(text)}” has no translation in {', '.join(languages)}."
    return Problem(path, line, "text-without-translation", said, fix, key=text)


def shorten(text):
    """A text that may be long, for a message."""
    text = " ".join(text.split())
    return text if len(text) < 90 else text[:89] + "…"


def misfits(path, entries, language):
    """Translations with other placeholders, tags or links than their text, or without its space at an end."""
    for entry in entries:
        if entry.msgid_plural:
            pairs = [(entry.msgid_plural, form) for form in entry.msgstr_plural.values()]
        else:
            pairs = [(entry.msgid, entry.msgstr)]
        for text, translation in pairs:
            wrong = translation and "fuzzy" not in entry.flags and misfit(text, translation, bool(entry.msgid_plural))
            if wrong:
                said = f"{language}: the translation of “{shorten(entry.msgid)}” {wrong}."
                yield Problem(
                    path, entry.linenum, "translation-does-not-fit", said, "Use what the text uses.", key=said
                )
                break


def misfit(text, translation, plural=False):
    """What is wrong with the translation, or "". A plural form may leave the number out ("one lesson")."""
    for what, pattern in (("placeholders", PERCENT), ("placeholders", BRACES)):
        wanted, given = Counter(pattern.findall(text)), Counter(pattern.findall(translation))
        if given - wanted if plural else given != wanted:
            return f"has other {what}: {_listed(wanted)} became {_listed(given)}"
    if Counter(TAG.findall(text)) != Counter(TAG.findall(translation)):
        return "has other HTML tags"
    if foreign(text, translation):
        return f"brings “{shorten(foreign(text, translation))}”, which the text does not have"
    for end in (0, -1):
        if text[end].isspace() and not translation[end].isspace():
            return f"lacks the space at its {'end' if end else 'beginning'}: it would stick to the word beside it"
    return ""


def foreign(text, translation):
    """The first link or script of the translation that the text does not have."""
    known = {found.lower() for found in _outside(text)}
    return next((found for found in _outside(translation) if found.lower() not in known), "")


def _outside(text):
    """Links and scripts, without the punctuation of the sentence after a link."""
    found = (one[0] for one in FOREIGN.finditer(text))
    return [one.rstrip(END_OF_SENTENCE) if one.lower().startswith("http") else one for one in found]


def _listed(found):
    return ", ".join(sorted(found.elements())) or "none"


# React code: messages with an id, one JSON file per language.


def _messages(repo, part):
    """
    ``part``: the ``folders`` of the JSON files, and the files ``only`` whose texts belong there. The folders may be in
    another ``repository``. A message must be in one of them.
    """
    known = {name: {} for name in LANGUAGES.values()}
    for folder in _places(part, "folders"):
        for language, name in LANGUAGES.items():
            known[name] |= read_messages(repo.root / folder, language)
    files = repo.files("*.js", "*.jsx", "*.ts", "*.tsx", inside=part.get("only"))
    files = [path for path in files if not fits(path, ["*.test.*", *part.get("skip", [])])]
    question = json.dumps({"root": str(repo.root), "files": files})
    found = json.loads(run(["node", TOOLS / "js" / "messages.mjs"], stdin=question))
    for row in found:
        missing = [name for name in known if not known[name].get(row["id"])]
        if missing:
            fix = f"Add {row['id']} to the files in {_where(part, 'folders')}."
            yield without_translation(row["file"], row["line"], row["text"], missing, fix)
    for name, messages in known.items():
        pairs = [(row, messages[row["id"]]) for row in found if messages.get(row["id"])]
        for (row, _), wrong in zip(pairs, message_misfits([(row["text"], text) for row, text in pairs])):
            if wrong:
                said = f"{name}: the translation of “{shorten(row['text'])}” {wrong}."
                yield Problem(
                    row["file"], row["line"], "translation-does-not-fit", said, f"Correct {row['id']}.", key=said
                )


def read_messages(folder, language):
    """The messages of one language: id and text. Spanish is written es_419 or es-419."""
    for name in (language, language.replace("_", "-")):
        file = Path(folder) / f"{name}.json"
        if file.is_file():
            return json.loads(file.read_text(encoding="utf-8"))
    raise CheckError(f"{folder} has no {language}.json.")


def message_misfits(pairs):
    """What is wrong with each translation of a message, or ""."""
    needs = json.loads(
        run(["node", TOOLS / "js" / "icu.mjs"], stdin=json.dumps([one for pair in pairs for one in pair]))
    )
    return [_message_misfit(*pair, *needs[2 * number : 2 * number + 2]) for number, pair in enumerate(pairs)]


def _message_misfit(text, translation, wanted, given):
    if "error" in wanted:
        return ""
    if "error" in given:
        return f"cannot be read ({given['error']}); the English text would show"
    for what in ("values", "tags"):
        if wanted[what] != given[what]:
            return f"has other {what}: {', '.join(wanted[what]) or 'none'} became {', '.join(given[what]) or 'none'}"
    if foreign(text, translation):
        return f"brings “{shorten(foreign(text, translation))}”, which the text does not have"
    return ""
