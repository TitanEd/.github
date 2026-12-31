"""What stands in for the parts that are not here while a test calls the addresses."""

from unittest.mock import patch

from django.template import TemplateDoesNotExist


def start(test, show):
    """
    Until the end of the test: a page whose template is not here answers with what ``show`` makes of the values its view
    gives to it. The theme holds many of the pages.
    """
    from common.djangoapps.edxmako import shortcuts
    from django.template import loader

    for name, new in (
        # A refusal of the REST framework rolls back the request's transaction. Here that would be the test's own.
        ("rest_framework.views.set_rollback", lambda: None),
        (
            "common.djangoapps.edxmako.shortcuts.render_to_string",
            _or_its_values(shortcuts.render_to_string, "dictionary", show),
        ),
        ("django.template.loader.render_to_string", _or_its_values(loader.render_to_string, "context", show)),
    ):
        patcher = patch(name, new)
        patcher.start()
        test.addCleanup(patcher.stop)


def _or_its_values(render, context_at, show):
    def rendered(template_name, *args, **kwargs):
        try:
            return render(template_name, *args, **kwargs)
        except TemplateDoesNotExist:
            return show(kwargs.get(context_at) or (args[0] if args else None) or {})

    return rendered
