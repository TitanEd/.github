"""
Settings of the tests: those of the platform's own tests, without a password for MongoDB, as Tutor writes them. The
databases are in memory, for scripts too.
"""

import os

from checks_common import leave_out

leave_out()
if os.environ.get("SERVICE_VARIANT") == "cms":
    from cms.envs.test import *
else:
    from lms.envs.test import *

globals()["DOC_STORE_CONFIG"].update(user=None, password=None)
# The forum looks for a server of its own, thirty seconds each time.
FORUM_MONGODB_CLIENT_PARAMETERS = {"host": os.environ.get("EDXAPP_TEST_MONGO_HOST", "localhost")}
for database in globals()["DATABASES"].values():
    database["NAME"] = ":memory:"

# Tutor gives the LMS the address of Studio.
CMS_ROOT_URL = globals().get("CMS_ROOT_URL") or "http://localhost:8001"
