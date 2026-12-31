#!/usr/bin/env bash
# Starts a throwaway Open edX with our packages in it, for tests that need the real platform.
#
#   ./start.sh <image> <folder of the package> [folders of other packages it works with]
#
# The packages are copied, so nothing is written into their folders. "docker rm -f checks-platform checks-mongodb"
# ends it. CHECKS_CPUS and CHECKS_MEMORY limit what it takes from the computer.
set -euo pipefail

image=$1
package=$(cd "$2" && pwd)
shift 2
here=$(cd "$(dirname "$0")/.." && pwd)

docker rm --force --volumes checks-platform checks-mongodb >/dev/null 2>&1 || true
docker network create checks >/dev/null 2>&1 || true
docker run --detach --quiet --name checks-mongodb --network checks --cpus 1 --memory 1g --tmpfs /data/db \
  "${CHECKS_MONGODB:-mongo:7.0.28}" >/dev/null
docker run --detach --quiet --name checks-platform --network checks --user root --entrypoint sleep \
  --publish 127.0.0.1:8973:8973 \
  --cpus "${CHECKS_CPUS:-$(nproc)}" --memory "${CHECKS_MEMORY:-6g}" \
  --env PACKAGE="/mnt/$(basename "$package")" --env PYTHONPATH=/mnt/checks/platform:/mnt/checks/platform/inside --env PYTHONDONTWRITEBYTECODE=1 \
  --env LMS_CFG=/mnt/checks/platform/settings/databases.yml --env CMS_CFG=/mnt/checks/platform/settings/databases.yml \
  --env EDXAPP_TEST_MONGO_HOST=checks-mongodb --env PYTEST_XDIST_AUTO_NUM_WORKERS="${CHECKS_CPUS:-$(nproc)}" \
  "$image" infinity >/dev/null

"$here/platform/bring.sh" "$here" checks
docker exec checks-platform /mnt/checks/platform/setup.sh
for folder in "$@" "$package"; do
  "$here/platform/bring.sh" "$folder"
done
