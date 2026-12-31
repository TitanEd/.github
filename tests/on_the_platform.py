"""
The checks that need Open edX find the mistakes of the small package in ``platform/sample``, and nothing else.

    platform/start.sh overhangio/openedx:22.0.2 platform/sample && python -m pytest tests/on_the_platform.py

Its name keeps pytest from running it with the other tests, which need no container.
"""

import pathlib

import pytest

from checks.__main__ import run_check

SAMPLE = pathlib.Path(__file__).resolve().parent.parent / "platform" / "sample"
MISTAKES = {
    "loads": ["import-leads-nowhere shop/views.py", "module-does-not-load shop/broken.py"],
    "migrations": ["change-without-migration shop/models.py"],
    "tests": ["test-fails shop/tests/test_shop.py"],
    "repeated-queries": ["query-for-every-row shop/views.py"],
    "access": [
        *["address-crashes shop/views.py"] * 2,
        "address-without-example shop/views.py",
        "list-out-of-date tests/access/open.yml",
        *["open-to-every-account shop/views.py"] * 2,
        *["open-to-everyone shop/views.py"] * 2,
    ],
    # The broken link is one of the platform's own footer.
    "pages": [f"{rule} .github/pages.yml" for rule in ("broken-link", "broken-picture", "file-missing")],
}


@pytest.mark.parametrize("name", MISTAKES)
def test_the_mistakes_of_the_sample(name):
    result = run_check(name, SAMPLE)
    if result.error:
        pytest.fail(result.error, pytrace=False)
    assert sorted(f"{found.rule} {found.file}" for found in result.new + result.old) == MISTAKES[name]
