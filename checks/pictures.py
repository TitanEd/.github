"""Pictures: each one can be opened, is what its name says, and is not needlessly big."""

import warnings

from PIL import Image, UnidentifiedImageError

from .core import Problem

KINDS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "gif": "GIF", "webp": "WEBP", "ico": "ICO"}
LIMIT_KB = 300


def pictures(repo):
    """All pictures of the repository, also those we did not draw."""
    limit = repo.settings.of("pictures", "limit_kb", LIMIT_KB)
    for path in repo.files(*(f"*.{kind}" for kind in KINDS), "*.svg", everything=True):
        kilobytes = (repo.root / path).stat().st_size // 1024
        if kilobytes > limit and not (path.endswith(".svg") and "<font" in repo.read(path)):
            text = f"The picture has {kilobytes} KB; the limit is {limit} KB."
            fix = "Save it smaller, as WebP or with fewer pixels."
            yield Problem(path, 1, "big-picture", text, fix, key="big", size=kilobytes)
        kind = path.rsplit(".", 1)[-1].lower()
        if kind in KINDS and (wrong := _wrong(repo.root / path, KINDS[kind])):
            yield Problem(path, 1, "broken-picture", wrong, "Save the picture again.")


def _wrong(file, expected):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(file) as picture:
                picture.load()
                found = picture.format
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        return f"The picture cannot be opened: {str(error).replace(str(file), 'the file')[:80]}"
    return "" if found == expected else f"The file is a {found} picture but its name says {expected}."
