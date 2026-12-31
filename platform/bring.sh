#!/usr/bin/env bash
# Puts one version of a package into the platform that start.sh started: ./bring.sh <folder> [name of the package]
set -euo pipefail

folder=$(cd "$1" && pwd)
place=/mnt/${2:-$(basename "$folder")}

files() {
  cd "$folder"
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git ls-files -z --cached --others --exclude-standard |
      tar --null --files-from=- --create --ignore-failed-read 2>/dev/null
  else # downloaded by a workflow
    tar --create --exclude=__pycache__ --exclude=node_modules .
  fi
}

docker exec checks-platform sh -c "rm -rf '$place' && mkdir -p '$place'"
# With the time of now: compiled templates of another version are older then, and are not used.
(files) | docker exec --interactive checks-platform tar --extract --touch --no-same-owner --directory "$place"
if [ "$place" != /mnt/checks ]; then
  docker exec checks-platform /mnt/checks/platform/install.sh "$place"
fi
docker exec checks-platform sh -c "echo '$folder' > '$place.version'"
