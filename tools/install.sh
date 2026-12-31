#!/usr/bin/env bash
# Installs the tools of the checks into one folder: ./install.sh <folder> [version of Open edX]
# Every version is fixed, and each download is compared with its checksum.
set -euo pipefail

folder=$1
platform=${2:-}
here=$(cd "$(dirname "$0")" && pwd)

GITLEAKS=8.30.1
GITLEAKS_SHA=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
ACTIONLINT=1.7.12
ACTIONLINT_SHA=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8

mkdir -p "$folder"

download() { # <address> <checksum> <program>
  local file
  file=$(mktemp)
  curl --silent --show-error --fail --location --retry 3 --output "$file" "$1"
  echo "$2  $file" | sha256sum --check --quiet
  tar --extract --gzip --file "$file" --directory "$folder/python/bin" "$3"
  rm "$file"
}

python3 -m venv "$folder/python"
"$folder/python/bin/pip" install --quiet --disable-pip-version-check --require-hashes --requirement "$here/uv.txt"
"$folder/python/bin/uv" pip install --quiet --python "$folder/python/bin/python" --require-hashes \
  --requirement "$here/requirements.txt"

releases=https://github.com
download "$releases/gitleaks/gitleaks/releases/download/v$GITLEAKS/gitleaks_${GITLEAKS}_linux_x64.tar.gz" \
  "$GITLEAKS_SHA" gitleaks
download "$releases/rhysd/actionlint/releases/download/v$ACTIONLINT/actionlint_${ACTIONLINT}_linux_amd64.tar.gz" \
  "$ACTIONLINT_SHA" actionlint

(cd "$here" && npm ci --no-audit --no-fund --ignore-scripts --loglevel=error)

# Only the names of the platform's files and the few folders the checks read, not its history.
if [ -n "$platform" ] && [ ! -d "$folder/platform" ]; then
  git clone --quiet --depth 1 --filter=blob:none --sparse --branch "$platform" \
    https://github.com/openedx/openedx-platform "$folder/platform" 2>/dev/null
  git -C "$folder/platform" sparse-checkout set --no-cone \
    /scripts/ /requirements/edx/base.txt /lms/envs/ /cms/envs/ /openedx/envs/
fi
