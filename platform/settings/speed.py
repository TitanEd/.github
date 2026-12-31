"""Settings of the checks "new-site" and "speed": those of the tests, with a MySQL like the one of a real site."""

import os

if os.environ.get("SERVICE_VARIANT") == "cms":
    from cms.envs.tutor.test import *
else:
    from lms.envs.tutor.test import *


def _database():
    return {
        "ENGINE": "django.db.backends.mysql",
        "HOST": "checks-mysql",
        "NAME": "openedx",
        "USER": "root",
        "PASSWORD": "",
        "ATOMIC_REQUESTS": True,
        "OPTIONS": {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
        "TEST": {"NAME": "openedx", "CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci"},
    }


DATABASES = {"default": _database(), "student_module_history": _database()}
DATABASES["student_module_history"]["TEST"] = {"MIRROR": "default"}  # else every migration would run twice
