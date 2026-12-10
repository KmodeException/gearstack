#!/usr/bin/env bash
#
# Prueba end-to-end del stack Docker de GearStack en modo local.
#
#   ./scripts/test_docker_stack.sh              # construye, levanta y prueba
#   ./scripts/test_docker_stack.sh --teardown   # baja el stack al terminar
#
# Que valida:
#   - docker compose config (el compose es valido)
#   - la imagen se construye
#   - Postgres arranca y la app aplica migraciones
#   - /health/ responde
#   - alta de usuario, inicio de sesion y creacion de items
#   - busqueda en vivo (HTMX), export CSV y estaticos hasheados
#   - el webhook rechaza una firma invalida con 400
#   - los limites de peticiones se respetan y el contador es compartido
#     (Redis) entre los workers de gunicorn
#
set -euo pipefail

cd "$(dirname "$0")/.."

TEARDOWN=0
for arg in "$@"; do
    case "$arg" in
        --teardown) TEARDOWN=1 ;;
        *) echo "Opcion desconocida: $arg" >&2; exit 2 ;;
    esac
done

APP_PORT="${APP_PORT:-8000}"
BASE="http://127.0.0.1:${APP_PORT}"
JAR="$(mktemp -t gearstack-cookies.XXXXXX)"
EMAIL="test-$(date +%s)@gearstack.test"
PASSWD="Prueba-local-12345"

PASS=0
FAIL=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; PASS=$((PASS+1)); }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$1"; FAIL=$((FAIL+1)); }
step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }

check() {
    local label="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        ok "$label ($actual)"
    else
        bad "$label: esperado $expected, obtenido $actual"
    fi
}

code() {
    curl -s -o /dev/null -w '%{http_code}' "$@"
}

csrf_token() {
    # Extrae el token del formulario entregado en la entrada estandar.
    grep -o 'name="csrfmiddlewaretoken" value="[^"]*"' | head -1 | cut -d'"' -f4
}

cleanup() {
    if [ "$TEARDOWN" = "1" ]; then
        step "Bajando el stack"
        docker compose down -v || true
    fi
    rm -f "$JAR"
}
trap cleanup EXIT

# ---------------------------------------------------------------------------
step "0/8 Preflight"
if ! docker info >/dev/null 2>&1; then
    echo "  Docker no responde. Agrega tu usuario al grupo docker y reingresa." >&2
    exit 1
fi
ok "docker responde"

if [ ! -f .env ]; then
    echo "  Falta .env (variables de infraestructura de compose)." >&2
    echo "  Copia .env.example y define POSTGRES_PASSWORD y APP_PORT." >&2
    exit 1
fi
if [ ! -f .env.production ]; then
    echo "  Falta .env.production (configuracion de la app)." >&2
    exit 1
fi
ok "archivos de configuracion presentes"

# ---------------------------------------------------------------------------
step "1/8 El compose es valido"
if docker compose config >/dev/null 2>&1; then
    ok "docker compose config"
else
    bad "docker compose config reviso el error arriba"
    exit 1
fi

# ---------------------------------------------------------------------------
step "2/8 Construyendo la imagen"
if docker compose build; then
    ok "imagen construida"
else
    bad "fallo la construccion de la imagen"
    exit 1
fi

# ---------------------------------------------------------------------------
step "3/8 Levantando postgres y app"
docker compose up -d db app
ok "contenedores iniciados"

# ---------------------------------------------------------------------------
step "4/8 Esperando /health/"
READY=0
for _ in $(seq 1 60); do
    if [ "$(code "${BASE}/health/")" = "200" ]; then
        READY=1
        break
    fi
    sleep 2
done
if [ "$READY" = "1" ]; then
    ok "la app responde en /health/"
else
    bad "la app no respondio en 120s"
    docker compose logs --tail=40 app || true
    exit 1
fi

# ---------------------------------------------------------------------------
step "5/8 Migraciones aplicadas"
if docker compose exec -T app python manage.py migrate --check >/dev/null 2>&1; then
    ok "no quedan migraciones pendientes"
else
    bad "hay migraciones pendientes"
fi

# ---------------------------------------------------------------------------
step "6/8 Flujo de usuario"
check "landing anonima"          200 "$(code "${BASE}/")"
check "inventario sin sesion"    302 "$(code "${BASE}/inventario/")"
check "pagina de registro"       200 "$(code "${BASE}/accounts/signup/")"

TOKEN="$(curl -s -c "$JAR" "${BASE}/accounts/signup/" | csrf_token)"
if [ -z "$TOKEN" ]; then
    bad "no se pudo extraer el token CSRF"
else
    ok "token CSRF obtenido"
fi

SIGNUP="$(code -b "$JAR" -c "$JAR" -X POST "${BASE}/accounts/signup/" \
    -H "Referer: ${BASE}/accounts/signup/" \
    -d "csrfmiddlewaretoken=$TOKEN" \
    -d "email=$EMAIL" \
    -d "full_name=Prueba Local" \
    -d "password1=$PASSWD" \
    -d "password2=$PASSWD" \
    -d "workspace_name=Espacio de Prueba")"
check "alta de usuario"          302 "$SIGNUP"

DASH="$(code -b "$JAR" "${BASE}/inventario/")"
check "dashboard con sesion"     200 "$DASH"

# Crear un item
TOKEN2="$(curl -s -b "$JAR" -c "$JAR" "${BASE}/inventario/items/new/" | csrf_token)"
ITEM="$(code -b "$JAR" -c "$JAR" -X POST "${BASE}/inventario/items/create/" \
    -H "Referer: ${BASE}/inventario/" \
    -d "csrfmiddlewaretoken=$TOKEN2" \
    -d "name=Taladro de prueba" \
    -d "quantity=3" \
    -d "status=available")"
case "$ITEM" in
    200|201|302) ok "alta de item ($ITEM)" ;;
    *) bad "alta de item: respuesta $ITEM" ;;
esac

LIST="$(curl -s -b "$JAR" "${BASE}/inventario/items/partial/?q=Taladro")"
if echo "$LIST" | grep -qi "Taladro"; then
    ok "el item aparece en la busqueda en vivo"
else
    bad "el item no aparece en la busqueda en vivo"
fi

CSV_HEAD="$(curl -s -o /dev/null -w '%{content_type}' -b "$JAR" "${BASE}/inventario/export.csv")"
if echo "$CSV_HEAD" | grep -qi "csv"; then
    ok "export CSV ($CSV_HEAD)"
else
    bad "export CSV devolvio $CSV_HEAD"
fi

# ---------------------------------------------------------------------------
step "7/8 Estaticos hasheados (WhiteNoise)"
STATIC_URL="$(curl -s -b "$JAR" "${BASE}/inventario/" | grep -o '/static/css/app\.[a-z0-9]*\.css' | head -1)"
if [ -n "$STATIC_URL" ]; then
    check "css hasheado accesible" 200 "$(code "${BASE}$STATIC_URL")"
else
    bad "no se encontro la URL del css hasheado"
fi

# ---------------------------------------------------------------------------
step "8/8 Webhook: notificacion invalida"
PROVIDER="$(grep -E '^BILLING_PROVIDER=' .env.production | cut -d= -f2 | tr -d '[:space:]' | tr 'A-Z' 'a-z')"
WEBHOOK_CODE="$(code -X POST "${BASE}/billing/webhook/" -d 'probe=1')"
case "$PROVIDER" in
    mercadopago|stripe|lemonsqueezy)
        check "webhook con firma mala (${PROVIDER})" 400 "$WEBHOOK_CODE"
        ;;
    flow)
        # Flow NO firma: el servidor consulta el estado en la API de Flow.
        # Sin credenciales no puede verificar nada y responde 503 (no 400)
        # para que el proveedor reintente en vez de dar la notificacion por
        # rechazada. Con credenciales reales y un token falso seria 400.
        check "webhook sin credenciales (${PROVIDER})" 503 "$WEBHOOK_CODE"
        ;;
    *)
        bad "proveedor de pago desconocido: ${PROVIDER}"
        ;;
esac

# -----------------------------------------------------------------------------
step "9/9 Limites de peticiones con cache compartida"
RATE_LOG="$(mktemp -t gearstack-rate-limits.XXXXXX)"
if uv run python scripts/test_rate_limits.py --base "${BASE}" >"$RATE_LOG" 2>&1; then
    ok "limites de peticiones (contador compartido en Redis)"
    tail -2 "$RATE_LOG" | sed "s/^/    /"
else
    bad "los limites de peticiones fallaron"
    tail -25 "$RATE_LOG" | sed "s/^/    /"
fi
rm -f "$RATE_LOG"

# -----------------------------------------------------------------------------
printf '\n\033[1mResultado: %d OK, %d FAIL\033[0m\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
    echo "Stack left up for inspection (--teardown to remove it)." >&2
    exit 1
fi
echo "Stack left up. To remove it: docker compose down -v"
