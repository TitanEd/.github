"""
Settings of the tests: those of the platform's own tests, without a password for MongoDB, as Tutor writes them. The
databases get a name, so that scripts can use them too.
"""

import os

if os.environ.get("SERVICE_VARIANT") == "cms":
    from cms.envs.test import *
else:
    from lms.envs.test import *

globals()["DOC_STORE_CONFIG"].update(user=None, password=None)
for database in globals()["DATABASES"].values():
    database.setdefault("NAME", ":memory:")

# Tutor gives the LMS the address of Studio.
CMS_ROOT_URL = globals().get("CMS_ROOT_URL") or "http://localhost:8001"
