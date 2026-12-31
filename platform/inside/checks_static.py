"""Style sheets, scripts and pictures as on a real site, which has collected all of them in one place."""

from functools import cache

from django.contrib.staticfiles.finders import get_finders
from openedx.core.storage import DevelopmentStorage
from pipeline.finders import PipelineFinder


@cache
def _is_there(name):
    # That one would ask the storage again.
    return any(finder.find(name) for finder in get_finders() if not isinstance(finder, PipelineFinder))


class Storage(DevelopmentStorage):
    """Knows every file that the server gives, without copying them first."""

    def exists(self, name):
        return _is_there(name)
