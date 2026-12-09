#!/usr/bin/env bash
#
# Verificacion del despliegue de GearStack.
# Ejecuta los chequeos de Django contra la configuracion de produccion.
#
#   ./scripts/verify_deploy.sh
#
# Variables de entorno obligatorias (normalmente vienen de .env.production):
#   DJANGO_SECRET_KEY, DATABASE_URL, ALLOWED_HOSTS
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f .env.production ]; then
    set -a
    # shellcheck disable=SC1091
    . .env.production
    set +a
fi

export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-gearstack_core.settings.production}"

echo "==> 1/6 Chequeos de seguridad de Django (check --deploy)"
python manage.py check --deploy

echo
echo "==> 2/6 Migraciones pendientes (migrate --check)"
python manage.py migrate --check

echo
echo "==> 3/6 Estado de las migraciones"
python manage.py showmigrations | tail -n 12

echo
echo "==> 4/6 Recolectando estaticos"
python manage.py collectstatic --noinput --clear

echo
echo "==> 5/6 Suite de tests"
python manage.py test --noinput 2>&1 | tail -n 5

echo
echo "==> 6/6 Conexion a la base de datos"
python - <<'PY'
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "gearstack_core.settings.production")
django.setup()

from django.db import connection

with connection.cursor() as cursor:
    cursor.execute("SELECT version()")
    version = cursor.fetchone()[0]

from accounts.models import User
from inventory.models import Item

print(f"  motor: {connection.vendor}")
print(f"  base:  {connection.settings_dict['NAME']}")
print(f"  postgres: {version.split(',')[0]}")
print(f"  usuarios: {User.objects.count()} | items: {Item.objects.count()}")
PY

echo
echo "==> Verificacion completada sin errores."
