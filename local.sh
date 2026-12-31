#!/usr/bin/env bash
# Runs the checks on your own computer before you push.
#
#   ./local.sh ../my-repository main              all shared checks, compared with that branch
#   ./local.sh ../my-repository main syntax names only these
#
# Needs git, curl, Python 3.12 and Node 22 or newer. The first run installs the tools into ~/.cache/titaned-checks.
set -euo pipefail

if [ $# -lt 2 ]; then
  sed -n '2,8s/^# \{0,1\}//p' "$0"
  exit 2
fi
repository=$(cd "$1" && pwd)
branch=$2
shift 2
here=$(cd "$(dirname "$0")" && pwd)
tools=${TITANED_CHECKS_TOOLS:-$HOME/.cache/titaned-checks}
platform=${OPENEDX_VERSION:-release/verawood.1}

stamp=$(cat "$here/tools/requirements.txt" "$here/tools/package-lock.json" "$here/tools/install.sh" | sha256sum)
if [ "$(cat "$tools/stamp" 2>/dev/null)" != "$stamp" ]; then
  echo "Installing the tools into $tools ..."
  rm -rf "$tools/python"
  "$here/tools/install.sh" "$tools" "$platform"
  echo "$stamp" > "$tools/stamp"
fi

git -C "$repository" fetch --quiet origin "$branch"
before=$(mktemp --directory)
trap 'git -C "$repository" worktree remove --force "$before" 2>/dev/null || true' EXIT
git -C "$repository" worktree add --quiet --force --detach "$before" "$(git -C "$repository" merge-base HEAD FETCH_HEAD)"

echo "Only committed changes are checked."
docker exec checks-platform sh -c 'rm -f /mnt/*.version' 2>/dev/null || true  # it may have an older commit
cd "$here"
PLATFORM="$tools/platform" PATH="$tools/python/bin:$PATH" nice python -m checks "${@:-every}" \
  --head "$repository" --base "$before"
