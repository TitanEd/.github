#!/usr/bin/env bash
# Runs inside the platform: installs one of our packages with its requirements.
set -euo pipefail

export PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
place=$1
python=$(command -v python)
install() { uv pip install --quiet --python "$python" "$@"; }

extra="$place/.github/platform/requirements.txt"
if [ -f "$extra" ]; then
  install --no-deps --requirement "$extra"
fi
for folder in "$place" "$place/backend"; do
  if [ -f "$folder/setup.py" ]; then
    install --no-build-isolation --editable "$folder"
    break
  fi
done
