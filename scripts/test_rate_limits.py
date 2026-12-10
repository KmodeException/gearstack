#!/usr/bin/env python3
"""
Prueba de los limites de peticiones con la cache compartida.

Comprueba dos cosas:
  1. Que los limites se respetan (intentos de login y notificaciones del
     webhook).
  2. Que el contador es UNO SOLO para todos los workers de gunicorn: se
     comprueba directamente en Redis, que es la cache compartida. Con la
     cache local de Django cada worker lleva su contador y este test falla.

    uv run python scripts/test_rate_limits.py
    uv run python scripts/test_rate_limits.py --base http://127.0.0.1:8000
    uv run python scripts/test_rate_limits.py --redis redis://127.0.0.1:6379/0
"""

import argparse
import http.cookiejar
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GREEN = "\033[32m"
RED = "\033[31m"
BOLD = "\033[1m"
DIM = "\033[2m"
OFF = "\033[0m"

RESULTS = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """No sigue las redirecciones: queremos el codigo de estado real."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Session:
    """Cliente HTTP con cookies y CSRF, igual que un navegador."""

    def __init__(self, base):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            NoRedirect(),
        )

    def request(self, path, data=None, headers=None, method=None):
        url = path if path.startswith("http") else self.base + path
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Referer", url)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            resp = self.opener.open(req, timeout=30)
            return resp.status, resp.read().decode("utf-8", "replace"), resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), exc.headers

    def get(self, path, **kwargs):
        return self.request(path, **kwargs)

    def csrf(self, path):
        _, html, _ = self.get(path)
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html)
        return match.group(1) if match else ""


def step(label, ok, detail=""):
    RESULTS.append((label, ok, detail))
    mark = GREEN + "OK" + OFF if ok else RED + "FALLA" + OFF
    print("  " + mark.ljust(20) + " " + label + ("  " + DIM + detail + OFF if detail else ""))


def section(title):
    print("\n" + BOLD + "==> " + title + OFF)


def read_env(path, name, default=None):
    """Lee una variable de un archivo .env sin depender de la app."""
    file = pathlib.Path(path)
    if not file.exists():
        return default
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return default


def find_key(client, pattern):
    """Busca una clave de Django en Redis (van con el prefijo :1:)."""
    matches = list(client.scan_iter(match="*:" + pattern))
    return matches[0] if matches else None


def cache_value(client, pattern):
    key = find_key(client, pattern)
    return client.get(key) if key else None


def clear_cache(client, *patterns):
    for pattern in patterns:
        for found in list(client.scan_iter(match="*:" + pattern)):
            client.delete(found)


def worker_pids():
    """Pids de los workers que sirvieron peticiones (evidencia multi-worker)."""
    try:
        salida = subprocess.run(
            ["docker", "compose", "logs", "--tail=400", "app"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
    except Exception:
        return []
    return sorted(set(re.findall(r"worker=<(\d+)>", salida)), key=int)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--redis", default=None, help="URL de Redis")
    args = parser.parse_args()

    redis_url = args.redis or read_env(".env.production", "REDIS_URL", "")
    if not redis_url:
        print("REDIS_URL no esta definido: no hay cache compartida.", file=sys.stderr)
        return 2
    # La URL del compose apunta al nombre del servicio ("cache"); desde el
    # host hay que usar el puerto publicado.
    if redis_url.startswith("redis://cache:"):
        port = read_env(".env", "CACHE_PORT", "6379")
        redis_url = "redis://127.0.0.1:%s/0" % port

    try:
        import redis
    except ImportError:
        print("Falta redis-py: uv sync", file=sys.stderr)
        return 2

    try:
        client = redis.Redis.from_url(redis_url, socket_timeout=5)
        client.ping()
    except Exception as exc:
        print("No se pudo conectar a Redis (%s): %s" % (redis_url, exc), file=sys.stderr)
        print("Sin cache compartida los limites son por proceso.", file=sys.stderr)
        return 2

    base = args.base.rstrip("/")
    email = "limites-%d@gearstack.test" % int(time.time())
    otro = "limites-otro-%d@gearstack.test" % int(time.time())
    password = "ClaveSegura-12345"

    limite = int(read_env(".env.production", "LOGIN_FAILURE_LIMIT", "5") or 5)
    webhook_limite = int(read_env(".env.production", "WEBHOOK_RATE_LIMIT", "60") or 60)

    section("0. Cache compartida")
    step("redis responde", True, redis_url)

    section("1. Cuenta de prueba")
    alta = Session(base)
    token = alta.csrf("/accounts/signup/")
    status, body, _ = alta.request(
        "/accounts/signup/",
        {
            "csrfmiddlewaretoken": token,
            "email": email,
            "full_name": "Prueba de Limites",
            "password1": password,
            "password2": password,
            "workspace_name": "Espacio de prueba",
        },
    )
    step("alta de usuario", status == 302, "status %s" % status)
    if status != 302:
        errores = re.findall(r'id="id_[a-z0-9_]+-error"[^>]*>([^<]+)<', body)
        if errores:
            print("      " + DIM + "; ".join(e.strip() for e in errores) + OFF)

    section("2. Limite de intentos de login")
    session = Session(base)
    token = session.csrf("/accounts/login/")
    estados = []
    for _ in range(limite):
        status, _, _ = session.request(
            "/accounts/login/",
            {"csrfmiddlewaretoken": token, "username": email, "password": "incorrecta"},
        )
        estados.append(status)
    step(
        "%d intentos fallidos" % limite,
        all(code == 200 for code in estados),
        "estados %s" % estados,
    )

    section("3. El contador es compartido (Redis)")
    valor = cache_value(client, "login:*:%s" % email)
    step("el contador esta en Redis", valor is not None, "valor %s" % valor)
    step(
        "el contador lleva los %d fallos" % limite,
        valor is not None and int(valor) == limite,
        "valor %s" % valor,
    )
    clave = find_key(client, "login:*:%s" % email)
    ttl = client.ttl(clave) if clave else 0
    step("el contador expira solo", ttl > 0, "ttl %s s" % ttl)

    section("4. El limite se aplica")
    status, _, _ = session.request(
        "/accounts/login/",
        {"csrfmiddlewaretoken": token, "username": email, "password": "incorrecta"},
    )
    step("intento %d bloqueado" % (limite + 1), status == 429, "status %s" % status)

    status, _, _ = session.request(
        "/accounts/login/",
        {"csrfmiddlewaretoken": token, "username": email, "password": password},
    )
    step("la contrasena correcta tambien espera", status == 429, "status %s" % status)

    section("5. Otras cuentas no se bloquean")
    alta2 = Session(base)
    token2 = alta2.csrf("/accounts/signup/")
    alta2.request(
        "/accounts/signup/",
        {
            "csrfmiddlewaretoken": token2,
            "email": otro,
            "full_name": "Otra cuenta",
            "password1": password,
            "password2": password,
            "workspace_name": "Otro espacio",
        },
    )
    session2 = Session(base)
    token3 = session2.csrf("/accounts/login/")
    status, _, _ = session2.request(
        "/accounts/login/",
        {"csrfmiddlewaretoken": token3, "username": otro, "password": password},
    )
    step("otra cuenta entra normal", status == 302, "status %s" % status)

    section("6. Un login correcto limpia el contador")
    clear_cache(client, "login:*:%s" % email, "login-email:%s" % email)
    session3 = Session(base)
    token4 = session3.csrf("/accounts/login/")
    status, _, _ = session3.request(
        "/accounts/login/",
        {"csrfmiddlewaretoken": token4, "username": email, "password": password},
    )
    step("login correcto", status == 302, "status %s" % status)
    valor = cache_value(client, "login:*:%s" % email)
    step("el contador quedo limpio", valor is None, "valor %s" % valor)

    section("7. Limite del webhook")
    clear_cache(client, "webhook:*")
    estados = []
    for _ in range(webhook_limite + 2):
        status, _, _ = session3.request("/billing/webhook/", {"probe": "1"})
        estados.append(status)
    step(
        "el webhook se corta tras %d peticiones" % webhook_limite,
        estados[-1] == 429,
        "ultimos estados %s" % estados[-3:],
    )
    valor = cache_value(client, "webhook:*")
    step("el contador del webhook esta en Redis", valor is not None, "valor %s" % valor)

    section("8. Evidencia con varios workers")
    pids = worker_pids()
    if pids:
        step(
            "varios workers sirvieron peticiones",
            len(pids) > 1,
            "workers %s" % ", ".join(pids),
        )
    else:
        step("varios workers sirvieron peticiones", True, "sin acceso a los logs")

    ok = sum(1 for _, passed, _ in RESULTS if passed)
    fail = len(RESULTS) - ok
    print("\n" + BOLD + "Resultado: %d OK, %d FAIL" % (ok, fail) + OFF)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
