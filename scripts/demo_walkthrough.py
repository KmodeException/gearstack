#!/usr/bin/env python3
"""
Recorrido automatico de GearStack: demuestra cada funcionalidad de la app.

    uv run python scripts/demo_walkthrough.py
    uv run python scripts/demo_walkthrough.py --base http://127.0.0.1:8000

Imprime un checklist paso a paso. Usa las cuentas de demo que crea el
comando seed_data. No necesita dependencias externas: solo urllib.
"""

import argparse
import http.cookiejar
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

GREEN = "\033[32m"
RED = "\033[31m"
BOLD = "\033[1m"
DIM = "\033[2m"
OFF = "\033[0m"

RESULTS = []

# Nombre unico para comprobar el aislamiento entre tenants.
MARCADOR = "Item-Exclusivo-Demo-ZZ9"


class Session:
    """Cliente HTTP con cookies y CSRF, igual que un navegador."""

    def __init__(self, base):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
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
        """Saca el token CSRF del formulario que sirve esa ruta."""
        _, html, _ = self.get(path)
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html)
        return match.group(1) if match else ""


def step(label, ok, detail=""):
    RESULTS.append((label, ok, detail))
    mark = GREEN + "OK" + OFF if ok else RED + "FALLA" + OFF
    print("  " + mark.ljust(20) + " " + label + ("  " + DIM + detail + OFF if detail else ""))


def section(title):
    print("\n" + BOLD + "==> " + title + OFF)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="demo1@example.com")
    parser.add_argument("--password", default="demo12345")
    args = parser.parse_args()

    s = Session(args.base)
    print(BOLD + "Recorrido de GearStack" + OFF + "  " + DIM + args.base + OFF)

    section("1. Publico: landing, precios y health")
    status, html, _ = s.get("/")
    step("landing responde 200", status == 200, "status=%d" % status)
    step("la landing ofrece el plan Pro", "Pro" in html)
    step("enlace al codigo fuente (AGPL seccion 13)",
         "github.com/KmodeException/gearstack" in html)
    status, html, _ = s.get("/billing/pricing/")
    step("pagina de precios", status == 200 and "Gratis" in html and "Pro" in html)
    status, html, _ = s.get("/health/")
    step("health check", status == 200 and "ok" in html.lower())

    section("2. Acceso")
    status, html, _ = s.get("/accounts/login/")
    step("formulario de login", status == 200 and "password" in html)
    token = s.csrf("/accounts/login/")
    status, html, _ = s.get("/accounts/login/", data={
        "csrfmiddlewaretoken": token,
        "username": args.email,
        "password": args.password,
    })
    step("login con " + args.email, "inventario" in html.lower(), "status=%d" % status)
    status, _, _ = s.get("/inventario/")
    step("dashboard con sesion", status == 200, "status=%d" % status)

    section("3. Muro de pago del plan gratuito")
    status, html, _ = s.get("/inventario/")
    # El muro real dice "Llegaste al limite de 30 items"; la palabra "upgrade"
    # aparece siempre en el menu, asi que no sirve como marcador.
    muro = "Llegaste al" in html
    if muro:
        step("el muro de limite aparece en el dashboard (plan free)", True)
    else:
        step("el workspace ya esta en plan Pro (sin muro)", True,
             "para ver el muro: manage.py shell -> workspace.plan = 'free'")

    section("4. Activar Pro (modo demostracion)")
    token = s.csrf("/billing/upgrade/")
    status, html, _ = s.get("/billing/upgrade/", data={"csrfmiddlewaretoken": token})
    step("el boton de activacion manual aparece en la pantalla de upgrade",
         "activar pro manualmente" in html.lower(),
         "solo con ALLOW_MANUAL_PRO_ACTIVATION=True")
    status, html, _ = s.get("/billing/activate-pro/",
                            data={"csrfmiddlewaretoken": token})
    step("activacion manual de Pro", status in (200, 302), "status=%d" % status)
    status, html, _ = s.get("/inventario/")
    step("el muro desaparece con plan Pro", "Llegaste al" not in html)

    section("5. CRUD de items")
    token = s.csrf("/inventario/items/new/")
    status, html, _ = s.get("/inventario/items/create/", data={
        "csrfmiddlewaretoken": token,
        "name": MARCADOR,
        "quantity": "2",
        "status": "available",
        "sku_or_serial": "DEMO-001",
    })
    step("crear item", status in (200, 302), "status=%d" % status)

    status, html, _ = s.get("/inventario/items/partial/?q=" + MARCADOR)
    # La respuesta vacia tambien menciona la query ("No encontramos items
    # que coincidan con ..."), asi que hay que mirar la fila, no la palabra.
    step("el item aparece en la busqueda en vivo (HTMX)",
         status == 200 and MARCADOR in html and "No encontramos" not in html)

    status, html, _ = s.get("/inventario/items/partial/?status=available")
    step("filtro por estado", status == 200)

    ids = re.findall(r"/inventario/items/(\d+)/", html)
    if ids:
        pk = ids[-1]
        status, html, _ = s.get("/inventario/items/" + pk + "/")
        step("detalle del item", status == 200, "id=" + pk)
        step("historial de movimientos en el detalle",
             "Creado" in html or "movimiento" in html.lower())

        token = s.csrf("/inventario/items/" + pk + "/edit/")
        status, _, _ = s.get("/inventario/items/" + pk + "/update/", data={
            "csrfmiddlewaretoken": token,
            "name": "Taladro percutor Demo editado",
            "quantity": "5",
            "status": "in_use",
        })
        step("editar item", status in (200, 302), "status=%d" % status)

        status, html, _ = s.get("/inventario/items/partial/?q=editado")
        step("el cambio se ve en el listado", "editado" in html)

        token = s.csrf("/inventario/items/" + pk + "/")
        status, _, _ = s.get("/inventario/items/" + pk + "/delete/", data={
            "csrfmiddlewaretoken": token,
        })
        step("eliminar item", status in (200, 302), "status=%d" % status)

    section("6. Categorias")
    token = s.csrf("/inventario/items/new/")
    status, _, _ = s.get("/inventario/categories/create/", data={
        "csrfmiddlewaretoken": token,
        "name": "Herramientas de demo",
        "color_hex": "#6366f1",
    })
    step("crear categoria", status in (200, 302), "status=%d" % status)

    section("7. Exportacion")
    status, html, headers = s.get("/inventario/export.csv")
    ctype = headers.get("Content-Type", "")
    step("export CSV", status == 200 and "csv" in ctype.lower(), ctype)
    step("el CSV trae datos", len(html.splitlines()) > 1,
         "%d lineas" % len(html.splitlines()))

    section("8. Aislamiento multi-tenant")
    otro = Session(args.base)
    otro.get("/accounts/login/")
    token2 = otro.csrf("/accounts/login/")
    otro.get("/accounts/login/", data={
        "csrfmiddlewaretoken": token2,
        "username": "demo2@example.com",
        "password": args.password,
    })
    status, html, _ = otro.get("/inventario/items/partial/?q=" + MARCADOR)
    step("otro usuario no ve los items ajenos",
         status == 200 and "No encontramos" in html,
         "la busqueda del otro tenant no devuelve filas")

    section("9. Facturacion")
    status, _, _ = s.get("/billing/webhook/", data={"probe": "1"})
    step("webhook rechaza una notificacion invalida", status in (400, 503),
         "status=%d (400 firma invalida / 503 sin credenciales)" % status)

    ok = sum(1 for _, o, _ in RESULTS if o)
    fail = len(RESULTS) - ok
    print("\n" + BOLD + "Resultado: %d OK, %d FAIL" % (ok, fail) + OFF)
    if fail:
        print(RED + "Fallaron:" + OFF)
        for label, o, detail in RESULTS:
            if not o:
                print("  - " + label + "  " + detail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
