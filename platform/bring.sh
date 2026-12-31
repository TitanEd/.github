#!/usr/bin/env bash
# Puts one version of a package into the platform that start.sh started: ./bring.sh <folder> [name of the package]
set -euo pipefail

folder=$(cd "$1" && pwd)
place=/mnt/${2:-$(basename "$folder")}

docker exec checks-platform sh -c "rm -rf '$place' && mkdir -p '$place'"
git -C "$folder" ls-files -z --cached --others --exclude-standard |
  (cd "$folder" && tar --null --files-from=- --create --ignore-failed-read 2>/dev/null) |
  docker exec --interactive checks-platform tar --extract --no-same-owner --directory "$place"
if [ "$place" != /mnt/checks ]; then
  docker exec checks-platform /mnt/checks/platform/install.sh "$place"
fi
docker exec checks-platform sh -c "echo '$folder' > '$place.version'"
