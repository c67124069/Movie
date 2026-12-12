#!/usr/bin/env bash
set -euo pipefail

mkdir -p "$(dirname "${SQLITE_PATH:-/app/data/db.sqlite3}")" /app/media /app/staticfiles

if [ "${RUN_INIT_ON_START:-1}" = "1" ]; then
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput
    python manage.py seed_demo --if-empty
fi

exec "$@"
