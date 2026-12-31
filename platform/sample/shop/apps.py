"""The app, as a plugin of the LMS."""

from django.apps import AppConfig


class ShopConfig(AppConfig):
    """Orders of people."""

    name = "shop"
    default_auto_field = "django.db.models.AutoField"
    plugin_app = {"url_config": {"lms.djangoapp": {"namespace": "shop", "regex": "^shop/", "relative_path": "urls"}}}
