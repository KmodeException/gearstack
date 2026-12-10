#!/usr/bin/env bash
#
# Stack de PRUEBAS aislado para la VPS.
#
# Levanta GearStack en un proyecto de Compose PROPIO, publicado SOLO en
# loopback y con acceso por tunel SSH. No toca el nginx del host ni el
# servicio que ya corre en la VPS: no hay 80/443, no hay server block, no hay
# dominio y por lo tanto la app no queda indexada ni accesible desde
# internet. Es un banco de pruebas, no un despliegue.
#
# Uso (en la VPS):
#   scripts/vps_test_stack.sh up       # levanta el stack de pruebas
#   scripts/vps_test_stack.sh test     # corre la suite dentro del stack
#   scripts/vps_test_stack.sh logs     # logs de la app
#   scripts/vps_test_stack.sh status   # estado
#   scripts/vps_test_stack.sh down     # apaga y borra SOLO este stack

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/gearstack-test}"
APP_PORT="${APP_PORT:-8010}"
CACHE_PORT="${CACHE_PORT:-6380}"
PROJECT_NAME="${COMPOSE_PROJECT_NAME:-gearstack-test}"
REPO_URL="${REPO_URL:-git@github.com:KmodeException/gearstack.git}"
BRANCH="${BRANCH:-main}"

log() { printf '[stack-test] %s\n' "$*"; }
die() { printf '[stack-test] ERROR: %s\n' "$*" >&2; exit 1; }

require_docker() {
  command -v docker >/dev/null 2>&1 || die "docker no esta instalado"
  docker compose version >/dev/null 2>&1 || die "falta el plugin de docker compose"
}

# El aislamiento depende de que los puertos esten libres: si estan tomados
# se aborta en vez de tumbar el servicio de otro.
require_ports_free() {
  local port
  for port in "$APP_PORT" "$CACHE_PORT"; do
    if ss -ltn 2>/dev/null | grep -qE ":(${port})\b"; then
      die "el puerto ${port} ya esta ocupado: elige otro con APP_PORT=... / CACHE_PORT=..."
    fi
  done
}

require_no_other_project() {
  if docker ps -a --format '{{.Names}}' | grep -q "^${PROJECT_NAME}_"; then
    die "ya existe el proyecto ${PROJECT_NAME}: usa 'down' antes de 'up'"
  fi
}

prepare_code() {
  if [ -d "$APP_DIR/.git" ]; then
    log "actualizando el codigo en $APP_DIR"
    git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
    git -C "$APP_DIR" checkout --quiet "$BRANCH"
    git -C "$APP_DIR" pull --quiet --ff-only origin "$BRANCH"
  else
    log "clonando en $APP_DIR"
    git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
  fi
}

# Los dos archivos de entorno se generan en la VPS con valores descartables.
# Los de produccion (pago, SMTP, dominio) NO se tocan: el stack de pruebas
# usa credenciales falsas a proposito.
prepare_env() {
  local secret pgpass webhook
  secret="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
  pgpass="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  webhook="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"

  cat > "$APP_DIR/.env" <<EOF
# Stack de PRUEBAS: valores descartables, nunca de produccion.
POSTGRES_DB=gearstacktest
POSTGRES_USER=gearstack
POSTGRES_PASSWORD=${pgpass}
APP_PORT=${APP_PORT}
CACHE_PORT=${CACHE_PORT}
COMPOSE_PROJECT_NAME=${PROJECT_NAME}
EOF

  cat > "$APP_DIR/.env.production" <<EOF
# Stack de PRUEBAS: sin TLS (solo loopback + tunel SSH) y sin credenciales
# reales de pago ni de correo.
DJANGO_SETTINGS_MODULE=gearstack_core.settings.production
DJANGO_SECRET_KEY=${secret}
DJANGO_DEBUG=False
ALLOWED_HOSTS=localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=http://localhost:${APP_PORT},http://127.0.0.1:${APP_PORT}
SECURE_SSL_REDIRECT=False
SESSION_COOKIE_SECURE=False
CSRF_COOKIE_SECURE=False
TRUST_PROXY_HEADERS=False
DATABASE_URL=postgres://gearstack:${pgpass}@db:5432/gearstacktest
REDIS_URL=redis://cache:6379/0
FREE_PLAN_ITEM_LIMIT=30
BILLING_PROVIDER=flow
BILLING_WEBHOOK_SECRET=${webhook}
BILLING_FLOW_API_KEY=
BILLING_FLOW_SECRET_KEY=
BILLING_MP_ACCESS_TOKEN=
BILLING_CHECKOUT_URL=
BILLING_PRO_PRICE_LABEL='\$9.990 CLP/mes'
BILLING_PRO_PRICE_AMOUNT=9990
BILLING_CURRENCY=CLP
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
DEFAULT_FROM_EMAIL=no-reply@localhost
# Base de los enlaces de los correos (reset de contrasena, bienvenida).
SITE_URL=http://localhost:${APP_PORT}
GUNICORN_BIND=0.0.0.0:8000
GUNICORN_WORKERS=2
EOF

  chmod 600 "$APP_DIR/.env" "$APP_DIR/.env.production"
}

compose() {
  docker compose --project-name "$PROJECT_NAME" --project-directory "$APP_DIR" -f "$APP_DIR/docker-compose.yml" "$@"
}

cmd_up() {
  require_docker
  require_ports_free
  require_no_other_project
  mkdir -p "$APP_DIR"
  prepare_code
  prepare_env
  log "construyendo la imagen"
  compose build
  log "aplicando migraciones"
  compose run --rm app python manage.py migrate --noinput
  log "sembrando datos de prueba"
  compose run --rm app python manage.py seed_data --items 30 --users 3 || log "seed omitido"
  log "levantando el stack"
  compose up -d
  log "listo. Desde tu equipo:"
  printf '    ssh -N -L %s:127.0.0.1:%s gearstack-vps\n' "$APP_PORT" "$APP_PORT"
  printf '    y abre http://127.0.0.1:%s/\n' "$APP_PORT"
  log "recuerda: esto es solo loopback. No hay dominio ni TLS."
}

cmd_test() {
  require_docker
  [ -d "$APP_DIR" ] || die "el stack no existe: corre 'up' primero"
  log "corriendo la suite contra PostgreSQL y Redis del stack"
  compose run --rm app python manage.py test --verbosity 2
}

cmd_logs() {
  require_docker
  compose logs -f app
}

cmd_status() {
  require_docker
  compose ps
  log "puertos (solo loopback):"
  ss -ltnp 2>/dev/null | grep -E ":(${APP_PORT})\b|:(${CACHE_PORT})\b" || log "sin listeners"
}

cmd_down() {
  require_docker
  [ -d "$APP_DIR" ] || die "el stack no existe"
  log "apagando SOLO el proyecto $PROJECT_NAME"
  compose down --volumes --remove-orphans
  log "hecho. El resto de la VPS quedo intacto."
}

case "${1:-up}" in
  up) cmd_up ;;
  test) cmd_test ;;
  logs) cmd_logs ;;
  status) cmd_status ;;
  down) cmd_down ;;
  *) die "uso: $0 {up|test|logs|status|down}" ;;
esac
