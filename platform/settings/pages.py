"""
Settings of the LMS a browser opens: those of the tests, with our theme, the platform's real style sheets and scripts,
the address the browser uses, and what Tutor sets on a real site.
"""

import pathlib

from lms.envs.tutor.test import *

PORT = 8973
LMS_BASE = SITE_NAME = f"localhost:{PORT}"
LMS_ROOT_URL = LMS_INTERNAL_ROOT_URL = f"http://{LMS_BASE}"

# A repository in /mnt that has a folder "lms" is a theme. The platform uses those of its files that were collected.
ENABLE_COMPREHENSIVE_THEMING = True
COMPREHENSIVE_THEME_DIRS = ["/mnt"]
globals()["MAKO_TEMPLATE_DIRS_BASE"].insert(0, pathlib.Path("/mnt"))
STATIC_ROOT = pathlib.Path("/tmp/checks/static")
STATIC_ROOT.mkdir(parents=True, exist_ok=True)
for theme in pathlib.Path("/mnt").glob("*/lms"):
    DEFAULT_SITE_THEME = theme.parent.name
    if not (STATIC_ROOT / DEFAULT_SITE_THEME).is_symlink():
        (STATIC_ROOT / DEFAULT_SITE_THEME).symlink_to(theme / "static")

globals()["STORAGES"]["staticfiles"]["BACKEND"] = "openedx.core.storage.DevelopmentStorage"
globals()["PIPELINE"]["PIPELINE_ENABLED"] = False
globals()["STATICFILES_DIRS"].append("/openedx/node_modules/@edx")
globals()["WEBPACK_LOADER"]["DEFAULT"].update(
    LOADER_CLASS="webpack_loader.loader.WebpackLoader", STATS_FILE="/openedx/staticfiles/webpack-stats.json"
)

PROFILE_IMAGE_DEFAULT_FILENAME = "images/profiles/default"
X_FRAME_OPTIONS = "SAMEORIGIN"
APPS = {
    "ACCOUNT": "account/",
    "ADMIN_CONSOLE": "admin-console",
    "AUTHN": "authn",
    "COMMUNICATIONS": "communications",
    "COURSE_AUTHORING": "authoring",
    "DISCUSSIONS": "discussions",
    "INSTRUCTOR": "instructor-dashboard",
    "LEARNER_HOME": "learner-dashboard/",
    "LEARNING": "learning",
    "ORA_GRADING": "ora-grading",
    "PROFILE": "profile/u/",
}
globals().update({f"{name}_MICROFRONTEND_URL": f"http://apps.localhost:{PORT}/{path}" for name, path in APPS.items()})
