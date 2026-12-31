#!/usr/bin/env bash
# Starts a throwaway Open edX with our packages in it, for tests that need the real platform.
#
#   ./start.sh <image> <folder of the package> [folders of other packages it works with]
#
# The packages are copied, so nothing is written into their folders. "docker rm -f checks-platform checks-mongodb"
# ends it. CHECKS_CPUS and CHECKS_MEMORY limit what it takes from the computer. The checks "new-site" and "speed" need a
# MySQL too: CHECKS_MYSQL names its image.
set -euo pipefail

image=$1
package=$(cd "$2" && pwd)
shift 2
here=$(cd "$(dirname "$0")/.." && pwd)

docker rm --force --volumes checks-platform checks-mongodb checks-mysql >/dev/null 2>&1 || true
docker network create checks >/dev/null 2>&1 || true
docker run --detach --quiet --name checks-mongodb --network checks --cpus 1 --memory 1g --tmpfs /data/db \
  "${CHECKS_MONGODB:-mongo:7.0.28}" >/dev/null
if [ -n "${CHECKS_MYSQL:-}" ]; then
  # Its statistics are always up to date (it plans every query by them), and nothing waits for the disk.
  docker run --detach --quiet --name checks-mysql --network checks --cpus 2 --memory 3g --tmpfs /var/lib/mysql:size=2g \
    --env MYSQL_ALLOW_EMPTY_PASSWORD=yes "$CHECKS_MYSQL" mysqld --character-set-server=utf8mb4 \
    --collation-server=utf8mb4_unicode_ci --skip-log-bin --innodb-doublewrite=0 --innodb-flush-log-at-trx-commit=0 \
    --innodb-stats-persistent=OFF --innodb-stats-transient-sample-pages=20 >/dev/null
fi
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
