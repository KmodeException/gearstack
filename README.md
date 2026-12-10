# GearStack

**Inventario y equipos para negocios que hoy usan planillas de Excel.**

GearStack es un micro-SaaS multi-tenant para gestionar herramientas, equipos o
stock: búsqueda instantánea, estados de uso, historial de movimientos y
exportación a CSV. Construido con Django + HTMX + Tailwind, en español.

---

## Stack

| Capa | Tecnología |
|---|---|
| Backend | Python 3.12 · Django 6.1 |
| Gestor de paquetes | [uv](https://github.com/astral-sh/uv) |
| Base de datos | SQLite (desarrollo) · PostgreSQL 16 (producción) |
| Cache | Redis 7 (producción) · local en memoria (desarrollo) |
| Frontend | Django Templates · HTMX 1.9 (vendorizado) · Tailwind CSS 3 (compilado) |
| Estáticos | WhiteNoise (con manifiesto y gzip) · CSS y JS propios, sin CDN |
| Servidor | Gunicorn (workers sync) detrás de nginx |
| Despliegue | Docker Compose (VPS) o systemd nativo |

---

## Puesta en marcha (desarrollo)

```bash
git clone git@github.com:KmodeException/gearstack.git
cd gearstack

uv sync                       # crea .venv e instala dependencias
cp .env.example .env          # opcional: ajustes locales

uv run python manage.py migrate
uv run python manage.py seed_data --items 50 --users 3
uv run python manage.py runserver
```

La app queda en <http://127.0.0.1:8000/>.

### Estilos (Tailwind)

El CSS de Tailwind va **compilado y versionado** (`static/css/tailwind.css`) y
HTMX está **vendorizado** (`static/js/htmx.min.js`): la app no depende de ningún
CDN, así que funciona sin salida a internet y no filtra la IP de quien la
visita. Node hace falta solo para recompilar estilos:

```bash
npm install            # tailwindcss + htmx.org (devDependencies)
npm run css            # recompila static/css/tailwind.css
npm run css:watch      # recompila al guardar
```

Si editas clases en las plantillas, recompila y commitea el CSS generado.

### Datos de prueba

Para ver la aplicación por dentro (credenciales, recorrido manual y recorrido
automático) ver **[docs/DEMO.md](docs/DEMO.md)**.

El comando `seed_data` crea usuarios demo:

| Email | Contraseña |
|---|---|
| `demo1@example.com` | `demo12345` |
| `demo2@example.com` | `demo12345` |
| `demo3@example.com` | `demo12345` |

> Cambia estas credenciales o bórralas antes de exponer la app.

---

## Estructura del proyecto

```text
gearstack/
├── gearstack_core/         # settings (base/development/production), urls, wsgi
├── accounts/               # User (por email) + Workspace multi-tenant
├── inventory/              # Category, Item, MovementLog + comandos seed_data
├── billing/                # SubscriptionStatus + webhooks de activación Pro
├── templates/              # base, landing, dashboard, modales, upgrade
│   └── includes/           # navegación compartida (desktop y móvil)
├── static/                 # css/js locales (Tailwind compilado + HTMX vendorizado)
├── tailwind.config.js      # configuración de Tailwind (con safelist)
├── package.json            # scripts de compilación del CSS
├── deploy/                 # nginx, systemd y guia VPS sin Docker
│   └── multiapps/          # topologia para VPS con varias apps
├── scripts/
│   ├── verify_deploy.sh    # chequeos de Django contra la config de produccion
│   ├── test_docker_stack.sh  # prueba end-to-end del stack Docker en local
│   ├── test_rate_limits.py  # verifica los limites con la cache compartida
│   └── demo_walkthrough.py  # recorrido automatico de la app
├── Dockerfile
├── docker-compose.yml       # stack base (db + cache + app) pensado para multi-app
├── docker-compose.tls.yml   # override: nginx con TLS dentro del contenedor
└── requirements.txt
```

---

## Modelo de datos

| Modelo | App | Campos clave |
|---|---|---|
| `User` | accounts | email (login), full_name |
| `Workspace` | accounts | name, owner, plan (free/pro) |
| `Category` | inventory | workspace, name, color_hex |
| `Item` | inventory | workspace, category, name, sku_or_serial, quantity, status, assigned_to, notes |
| `MovementLog` | inventory | item, action, previous_qty, new_qty, user, timestamp |
| `SubscriptionStatus` | billing | workspace, status, provider, current_period_end |

Cada `Item` y `Category` pertenece a un `Workspace`. Todas las vistas
filtran por el espacio de trabajo del usuario: un usuario **nunca** puede leer
ni modificar datos de otro tenant (cubierto por tests).

---

## Funcionalidades

- **Registro y login** por email; el `Workspace` personal se crea solo.
- **Reset de contraseña** por correo: enlace de un solo uso, aviso de cambio
  de contraseña y correo de bienvenida al crear la cuenta. El envío nunca
  tumba la petición: si el SMTP falla, la vista sigue y el error queda en el
  log.
- **Dashboard** con búsqueda en vivo (HTMX, `delay:300ms`), filtros por
  categoría y estado, sin recargar la página.
- **CRUD completo** desde modales rápidos (crear, editar, eliminar).
- **Historial de movimientos** por ítem: creación, cambios de cantidad y de
  estado quedan registrados con usuario y fecha.
- **Exportación a CSV** respetando los filtros activos.
- **Plan gratuito limitado a 30 ítems**, con muro de pago y redirección a la
  pantalla de upgrade.
- **Interfaz responsive y accesible**: en móvil la tabla se convierte en tarjetas
  (sin scroll horizontal), con foco visible, `skip link`, navegación por teclado
  en los modales (foco atrapado, `Escape` cierra y devuelve el foco), atajos
  `/` (buscar) y `n` (nuevo ítem) y respeto por `prefers-reduced-motion`.
- **Activación Pro por webhook** con verificación de firma (Flow y Mercado
  Pago, los que funcionan desde Chile; también Stripe y Lemon Squeezy).
- **Límites de peticiones** con contadores compartidos en Redis: 5 intentos
  de login por combinación (IP, email), 30 por IP y 20 por email; 60
  notificaciones de webhook por minuto; 20 peticiones de reset de contraseña
  por IP y 5 por email y hora. El contador es **uno solo para todos los
  workers** de gunicorn, así que el límite no se multiplica.

---

## Facturación

El plan vive en `Workspace.plan`. El webhook en
`/billing/webhook/` (POST, sin CSRF, con firma verificada) alterna el plan:

| Evento | Efecto |
|---|---|
| `order_created`, `subscription_created`, `checkout.session.completed`, `invoice.paid` | `plan = pro` |
| `subscription_cancelled`, `subscription_expired`, `invoice.payment_failed` | `plan = free` |

La firma se valida contra `BILLING_WEBHOOK_SECRET`:

- **Mercado Pago**: header `x-signature` = `ts=<ts>,v1=<hmac>` sobre el
  manifiesto `id:<data.id>;request-id:<x-request-id>;ts:<ts>;`.
- **Flow**: Flow **no firma** el webhook; llega un `token` y el servidor
  consulta el estado real en la API de Flow.
- **Stripe**: header `Stripe-Signature` = `t=<ts>,v1=<hmac>`.
- **Lemon Squeezy**: header `X-Signature` = HMAC-SHA256 hex del body crudo
  (la plataforma cerró los registros el 2026-11-16; solo para tiendas ya
  abiertas).

Si `BILLING_WEBHOOK_SECRET` está vacío, el webhook **rechaza** la petición.
Un webhook firmado correctamente pero sin credenciales del proveedor devuelve
**503**, para que el proveedor reintente en vez de darla por rechazada.

Además, el webhook solo acepta notificaciones con una marca de tiempo dentro
de la ventana de `WEBHOOK_TIMESTAMP_TOLERANCE` (300 s): una notificación
reenviada más tarde se rechaza. Y aplica un límite de 60 peticiones por
minuto y IP, con el contador compartido en Redis.

---

## Tests

```bash
uv run python manage.py test
```

130 tests cubren registro/login, reset de contraseña y envío de correo,
aislamiento multi-tenant, CRUD, búsqueda, límite del plan gratuito, exportación
CSV, webhooks de facturación, límites de peticiones con caché compartida y los
controles de seguridad (CSP, anti-replay, CSV injection).

---

## Despliegue

El bundle completo está en **[`docs/DEPLOY.md`](docs/DEPLOY.md)** y en
**[`deploy/VPS-NO-DOCKER.md`](deploy/VPS-NO-DOCKER.md)**.

Para el modelo de licencias (qué se puede cobrar bajo AGPL), los planes
publicados y las pasarelas de pago compatibles ver
**[`docs/MONETIZACION.md`](docs/MONETIZACION.md)**.

Resumen con Docker:

```bash
cp .env.example .env                                # infraestructura
cp .env.production.example .env.production          # config de la app
docker compose build
docker compose run --rm app python manage.py createsuperuser
docker compose up -d
```

En una VPS con **más de una app**, cada una va en su propio proyecto Compose
(publicando solo en loopback) y un único nginx en el host enruta por dominio.
Guía: [`deploy/multiapps/README.md`](deploy/multiapps/README.md).

Verificación previa o posterior al despliegue:

```bash
./scripts/verify_deploy.sh      # chequeos de Django contra la config de produccion
./scripts/test_docker_stack.sh  # prueba end-to-end del stack Docker en local
```

---

## Variables de entorno

Todas se describen en **`.env.example`** (desarrollo) y
**`.env.production.example`** (producción). Los archivos `.env*` reales
están en `.gitignore` y **nunca** se suben al repositorio.

Las más críticas:

| Variable | Para qué sirve |
|---|---|
| `DJANGO_SECRET_KEY` | Firma de cookies y tokens CSRF. **Obligatoria y única en producción**: sin ella la app no arranca. |
| `DJANGO_DEBUG` | `False` en producción. |
| `ALLOWED_HOSTS` | Dominios aceptados (protección contra Host header attacks). |
| `CSRF_TRUSTED_ORIGINS` | Orígenes https permitidos para POST. |
| `TRUST_PROXY_HEADERS` | `True` si la app está detrás de nginx (lee la IP real del cliente para los límites de peticiones). |
| `DATABASE_URL` | `postgres://...` en producción. |
| `REDIS_URL` | Caché compartida de los contadores de límites. **Obligatoria en producción**: sin ella cada worker cuenta por separado y el límite real se multiplica por el número de workers. |
| `BILLING_WEBHOOK_SECRET` | Verifica la firma de los webhooks de pago. |
| `WEBHOOK_TIMESTAMP_TOLERANCE` | Ventana anti-replay de las notificaciones de pago (300 s). |
| `LOGIN_FAILURE_LIMIT` | Fallos de login permitidos por combinación (IP, email). |
| `FREE_PLAN_ITEM_LIMIT` | Límite de ítems del plan gratuito (30). |
| `EMAIL_BACKEND` / `EMAIL_HOST` | Envío de correo (bienvenida, reset de contraseña, aviso de cambio). Con el backend SMTP, `EMAIL_HOST` es **obligatoria en producción**: sin ella la app no arranca. |
| `SITE_URL` | Base de los enlaces de los correos. Sin ella se usa el host de la petición. |
| `PASSWORD_RESET_EMAIL_LIMIT` | Peticiones de reset de contraseña por email y hora (5). |

---

## Licencia

**AGPL-3.0-only** — ver [LICENSE](LICENSE) y [NOTICE](NOTICE).

Qué te permite:

- Usar GearStack comercialmente, incluido operar tu propio SaaS cobrando
  suscripciones.
- Instalar una copia en tu servidor, modificarla y distribuir los cambios.
- Vender soporte, garantía, alojamiento gestionado y trabajo a medida.

Qué exige:

- Si modificas el código y lo sirves por red, debes ofrecer a tus usuarios el
  código fuente de tu versión modificada (sección 13). **Esto es lo que
  impide que alguien levante un clon modificado de tu SaaS en silencio.**

Por qué AGPL y no MIT: con MIT cualquiera podía redistribuir el código y
vender un servicio competidor sin publicar sus cambios. Con AGPL esa vía se
cierra, sin coste para la adopción — el repo sigue público y legible.

> [!NOTE]
> Bajo AGPL el derecho a instalar y ejecutar el software ya es gratuito para
> todos. Lo que se vende es el servicio: soporte, garantía, marca propia
> ("white label") y reventa. Detalle en [NOTICE](NOTICE).
