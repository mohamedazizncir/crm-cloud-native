#!/usr/bin/env bash
# Tests unitaires et d'intégration des trois services, en parallèle, sur un PostgreSQL jetable.
#   pip install -r services/requirements-dev.txt
set -euo pipefail
cd "$(dirname "$0")/../services"
PYTHON="${PYTHON:-python}"

if [ -z "${PGHOST:-}" ]; then
  docker run -d --rm --name crm-test-pg -e POSTGRES_PASSWORD=test -p 127.0.0.1::5432 postgres:16-alpine >/dev/null
  trap 'docker stop crm-test-pg >/dev/null' EXIT
  export PGPORT=$(docker port crm-test-pg 5432 | sed 's/.*://')   # port libre choisi par Docker
  until docker exec crm-test-pg pg_isready -h 127.0.0.1 -q; do sleep 0.5; done
fi

echec=0; pids=()
for s in clients ventes notifications; do
  (cd "$s" && "$PYTHON" -m pytest -q -c ../pytest.ini --rootdir=.. --confcutdir=.. tests 2>&1 | sed "s/^/[$s] /") & pids+=($!)
done
for p in "${pids[@]}"; do wait "$p" || echec=1; done
exit $echec
