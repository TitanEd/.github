"""Text people read that never reaches the translators."""

import json
import re

from .core import TOOLS, Problem, run
from .html import plain
from .python import ruff
from .security import semgrep


def texts(repo):
    """English text written straight into a template or into an answer of the server."""
    yield from semgrep(repo, [TOOLS / "semgrep" / "texts.yml"], "texts")
    # _(f"…") asks for the translation of the finished text, which nobody has translated.
    yield from ruff(repo, ["INT"], "texts")
    skipped = repo.settings.of("texts", "skip", [])
    left_out = set(repo.files(*skipped)) if skipped else set()
    pages = {path: _to_translate(repo.read(path)) for path in repo.files("*.html") if path not in left_out}
    question = {"pages": [{"file": path, "text": text} for path, text in pages.items()]}
    for row in json.loads(run(["node", TOOLS / "js" / "texts.mjs"], stdin=json.dumps(question))):
        words = re.sub(r"tplvalue\d+", "…", row["text"])
        # Real words only: "my-school", "GTM-XXX" or "media.example.com" are examples of codes and addresses.
        if len([word for word in words.split() if re.fullmatch(r"[(“\"]?[A-Za-z][a-z'’]+[.,:;!?)”\"]*", word)]) > 1:
            message = f"This text cannot be translated: “{words[:90]}”."
            yield Problem(row["file"], row["line"], "text-without-translation", message, "Write ${_('…')}.", key=words)


def _to_translate(source):
    """The page without the blocks that are translated already."""
    blocks = r"\{%-?\s*blocktrans(?:late)?\b.*?\{%-?\s*endblocktrans(?:late)?\s*-?%\}"
    return plain(re.sub(blocks, lambda match: "\n" * match[0].count("\n"), source, flags=re.DOTALL))
