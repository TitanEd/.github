"""
Who calls the addresses of a package in the access test, and what they ask for.

A package describes this in ``tests/access/people.py`` with one function, ``scene()``. It runs in a test, with an
empty database that is thrown away afterwards.
"""

from dataclasses import dataclass, field

VISITOR = "visitor"  # not signed in
LEARNER = "learner"  # an account without any rights
OTHER_SITE = "administrator of another site"
OWN = "administrator of the site"  # may do it: shows whether the address works with the values at all


@dataclass
class Caller:
    """One of the people above: the site they are on, and their account."""

    host: str
    user: object = None


@dataclass
class Scene:
    """
    What the addresses are called with: address parameter -> value. A name counts for every address ("course_id"), or
    for those that start with something ("slug@programs/").
    """

    callers: dict
    # A word in the name of every object of that site. A page that shows it to somebody of another site leaks it.
    mark: str = "Zebra"
    # Objects of the site of the administrator OWN.
    values: dict = field(default_factory=dict)
    # Parameters that choose a kind of answer and name no object, such as "light" or "dark".
    words: dict = field(default_factory=dict)
    # What a request sends: "PATCH /orders/<int:pk>/" -> {"title": "New"}. All others are empty. An address that looks
    # at the data before it looks at the person needs it: "the title is missing" does not say who may change the order.
    data: dict = field(default_factory=dict)

    def value(self, name, route):
        """The value of a parameter; the longest fitting start of the address wins."""
        fitting = [
            (len(start), value)
            for (known, _, start), value in (
                (key.partition("@"), value) for key, value in {**self.words, **self.values}.items()
            )
            if known == name and route.startswith(start)
        ]
        return max(fitting, key=lambda one: one[0])[1] if fitting else None
