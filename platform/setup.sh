#!/usr/bin/env bash
# Runs once inside the platform: the tools of its tests, and what Tutor would have mounted.
set -euo pipefail

export PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
platform=/openedx/edx-platform

pip install --quiet uv==0.14.0
if ! python -c "import pytest_django, factory, ddt, xdist" 2>/dev/null; then
  uv pip install --quiet --python "$(command -v python)" --requirement "$platform/requirements/edx/testing.txt"
fi
uv pip install --quiet --python "$(command -v python)" model-bakery==1.20.5
for service in lms cms; do
  cp /mnt/checks/platform/settings/test.py "$platform/$service/envs/tutor/"
done
cp /mnt/checks/platform/settings/pages.py "$platform/lms/envs/tutor/"
mkdir -p "$platform/test_root/log" "$platform/test_root/uploads"
cat /openedx/config/revisions.yml 2>/dev/null || true
