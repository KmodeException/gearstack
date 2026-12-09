#!/usr/bin/env bash
#
# Entrypoint del contenedor GearStack.
# Aplica migraciones y luego arranca el servidor indicado en CMD.
set -euo pipefail

echo "[gearstack] esperando la base de datos..."
if [ -n "${DATABASE_URL:-}" ]; then
    python - <<'PY' || true
import os, time, sys
import psycopg

url = os.environ["DATABASE_URL"]
dsn = url.replace("postgres://", "postgresql://", 1)
deadline = time.time() + 60
while time.time() < deadline:
    try:
        with psycopg.connect(dsn, connect_timeout=3):
            print("[gearstack] base de datos disponible")
            sys.exit(0)
    except Exception:
        time.sleep(2)
print("[gearstack] la base de datos no respondio a tiempo; se continua igual")
PY
fi

echo "[gearstack] aplicando migraciones..."
python manage.py migrate --noinput

if [ "${COLLECTSTATIC_ON_START:-0}" = "1" ]; then
    echo "[gearstack] recolectando estaticos..."
    python manage.py collectstatic --noinput
fi

echo "[gearstack] iniciando: $*"
exec "$@"
