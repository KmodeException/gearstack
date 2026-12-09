# Demo de GearStack

Como mirar la aplicacion por dentro, con que credenciales entrar y que
recorre el recorrido automatico.

---

## Credenciales de la demo

Las crea el comando seed_data:

| Email | Contrasena | Workspace | Items |
|---|---|---|---|
| demo1@example.com | demo12345 | Espacio de Supermercados RN S.Coop. | 60 |
| demo2@example.com | demo12345 | Espacio de Instalaciones ACMA S.A. | 60 |
| demo3@example.com | demo12345 | Espacio de Promociones IEH S.A. | 60 |

> **El campo de login se llama "Email" pero internamente es "username"** (lo
> que exige Django en AuthenticationForm). No cambia nada para quien
> escribe: el formulario pide el email y el password.

Las tres cuentas estan en plan **free** con 60 items, o sea **por sobre el
limite de 30**: al entrar se ve el muro de pago. Eso es a proposito, para
poder mostrar el flujo de upgrade.

---

## Recorrido manual (5 minutos)

| # | Pantalla | URL | Que mirar |
|---|---|---|---|
| 1 | Landing | / | Propuesta de valor, precios y el enlace "Codigo fuente" en el pie (AGPL seccion 13) |
| 2 | Login | /accounts/login/ | Entrar con demo1@example.com / demo12345 |
| 3 | Dashboard | /inventario/ | **El muro**: "Llegaste al limite de 30 items" con 60 items cargados |
| 4 | Upgrade | /billing/upgrade/ | Precio de Pro, lo que incluye y el boton de checkout (deshabilitado hasta que configures BILLING_CHECKOUT_URL) |
| 5 | Activar Pro | mismo sitio, boton "Activar Pro manualmente (modo demo)" | Activa el plan al instante. **Solo aparece con ALLOW_MANUAL_PRO_ACTIVATION=True**, que en produccion es False |
| 6 | Dashboard con Pro | /inventario/ | El muro desaparece; ya se pueden crear, editar y borrar items |
| 7 | Busqueda en vivo | escribe en el buscador | Filtra sin recargar (HTMX, 300 ms de debounce) |
| 8 | Filtros | selectores de categoria y estado | Se combinan con la busqueda |
| 9 | Modal de item | boton "Nuevo item" | Alta rapida sin salir del dashboard |
| 10 | Detalle de item | click en un item | Historial de movimientos: creacion, cambios de cantidad, cambios de estado, con usuario y fecha |
| 11 | Exportar CSV | boton de exportacion | Descarga el inventario respetando los filtros activos |
| 12 | Precios | /billing/pricing/ | La tabla de planes publica |

Para ver el **aislamiento entre tenants**: entra con demo2@example.com en
otra ventana y comprueba que no aparece nada de lo que crea demo1. Cada
cuenta ve solo su workspace.

---

## Recorrido automatico

Hay un script que hace el mismo recorrido por HTTP y verifica cada
funcionalidad, imprimiendo un checklist:

    uv run python scripts/demo_walkthrough.py

O contra otra instancia:

    uv run python scripts/demo_walkthrough.py --base http://127.0.0.1:8000

Cubre 9 secciones: landing y precios, acceso, muro de pago, activacion de
Pro, CRUD completo (crear, buscar, filtrar, ver detalle, editar, eliminar),
categorias, exportacion CSV, aislamiento entre tenants y rechazo de
notificaciones de pago invalidas.

Salida esperada: **25 OK, 0 FAIL**.

> El recorrido crea y borra un item de prueba y deja el workspace en plan
> Pro. Para volver al estado inicial:
>
>     docker compose exec app python manage.py shell -c "
>     from accounts.models import Workspace
>     Workspace.objects.update(plan=Workspace.Plan.FREE)"

---

## Levantar la demo desde cero

    # 1. Stack con Postgres y la app
    docker compose up -d db app

    # 2. Migraciones y datos de demo
    docker compose exec app python manage.py migrate
    docker compose exec app python manage.py seed_data --items 60 --users 3

    # 3. Abrir la app
    xdg-open http://127.0.0.1:8000/

---

## Que sigue sin estar demostrado

- **El pago real**: el webhook esta implementado y probado con mocks, pero
  nunca se ejecuto contra Flow ni contra Mercado Pago. Es el paso que falta.
- **La VPS**: el bundle se valido en local con el stack real de Docker, pero
  no con un dominio publico ni con certificados de Let's Encrypt.
