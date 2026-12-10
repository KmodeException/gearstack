# Despliegue de GearStack

Guía de despliegue para una VPS. Cubre las dos vías disponibles:

- **[Vía A — Docker Compose](#vía-a--docker-compose)**: app + PostgreSQL +
  nginx en contenedores. Recomendada si quieres replicar el entorno tal cual.
- **[Vía B — systemd nativo](#vía-b--systemd-nativo)**: gunicorn + systemd +
  PostgreSQL + nginx directamente en el host. Detalle en
  [`deploy/VPS-NO-DOCKER.md`](../deploy/VPS-NO-DOCKER.md).

> **Estado de la verificación**: el bundle se validó de forma **cerrada en
> local con el stack real de Docker**: imagen construida, PostgreSQL 16 en
> contenedor, migraciones aplicadas por el entrypoint, flujo completo de
> usuario (alta, sesión, ítems, búsqueda en vivo, CSV), estáticos hasheados
> con gzip y TLS con redirección 301 desde `:80`. Además se validaron las
> tres configs de nginx (`nginx -t` con la imagen oficial) y la convivencia
> de **dos apps aisladas** en la misma máquina.
>
> La prueba es reproducible: `./scripts/test_docker_stack.sh`. Revisa la
> sección [Checklist de verificación](#checklist-de-verificación) antes de dar
> por bueno el deploy en la VPS.

---

## Requisitos

| Recurso | Mínimo | Recomendado |
|---|---|---|
| CPU | 1 vCPU | 2 vCPU |
| RAM | 1 GB | 2 GB |
| Disco | 10 GB | 20 GB (con backups de Postgres) |
| SO | Linux con kernel 4.19+ | Debian 12 / Ubuntu 22.04 / Arch |

Puertos: 22 (SSH), 80 y 443 (HTTP/HTTPS). El 8000 queda solo en la red
interna de Docker o en localhost si usas systemd.

---

## Vía A — Docker Compose

Hay dos variantes según cuántas apps convivan en la VPS:

| Variante | Cuándo usarla | Quién termina el TLS |
|---|---|---|
| **A1 — nginx en el host** (recomendada si hay más de una app) | La VPS aloja varias apps | El nginx del host, con certbot |
| **A2 — nginx en el contenedor** | La VPS es exclusivamente para GearStack | El contenedor, con certbot + volumen `certs` |

La app se despliega igual en ambas; lo que cambia es quién posee los puertos
80/443 y cómo se enrutan los dominios.

> **Si tu VPS tiene más de una app, usa A1.** Cada app en su propio proyecto
> de Compose, publicando solo en loopback, y un único nginx en el host que
> enruta por `server_name`. Guía completa:
> [`deploy/multiapps/README.md`](../deploy/multiapps/README.md).

### 1. Preparar el servidor

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
sudo systemctl enable --now docker
```

### 2. Clonar y configurar

```bash
git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
cp .env.example .env                                # infraestructura
cp .env.production.example .env.production          # configuracion de la app
sudo nano .env
sudo nano .env.production
sudo chmod 600 .env .env.production
```

Hay **dos archivos de entorno** y no se mezclan:

| Archivo | Lo lee | Qué va ahí |
|---|---|---|
| `.env` | Docker Compose (interpolación de variables) | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `APP_PORT`, `COMPOSE_PROJECT_NAME` |
| `.env.production` | La app (servicio `app`, vía `env_file`) | `DJANGO_SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `BILLING_*`, flags de seguridad |

> [!WARNING]
> `POSTGRES_PASSWORD` va en **`.env`**, no en `.env.production`. El
> servicio `db` la recibe por interpolación de Compose; `env_file` solo
> aplica al servicio `app`. Si la dejas solo en `.env.production`, Compose
> aborta con `define POSTGRES_PASSWORD en .env.production`.

En `.env.production` **obligatorio**:

- `DJANGO_SECRET_KEY` — genera una con
  `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`.
  Sin ella (o con la clave por defecto) la app **no arranca**.
- `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` — con tu dominio **https**
- `BILLING_WEBHOOK_SECRET` — el secreto que entrega el proveedor de pagos

En `.env` **obligatorio**:

- `POSTGRES_PASSWORD` — contraseña de la base de datos
- `APP_PORT` — puerto de loopback donde publica la app (8000 por defecto;
  cámbialo si otra app ya lo usa)
- `COMPOSE_PROJECT_NAME` — nombre del proyecto (`gearstack`). Es lo que
  aísla contenedores, red y volumenes de las demás apps de la VPS.

### 3. Construir y levantar

```bash
cd /opt/gearstack
docker compose build
docker compose up -d db
docker compose run --rm app python manage.py migrate --noinput
docker compose run --rm app python manage.py createsuperuser
docker compose up -d
docker compose ps
```

El servicio `app` queda escuchando en `127.0.0.1:$APP_PORT`. Comprueba:

```bash
curl -s http://127.0.0.1:$APP_PORT/health/     # status: ok
```

### 4. TLS y dominio — variante A1 (nginx en el host)

```bash
sudo cp deploy/multiapps/nginx-gearstack.conf /etc/nginx/sites-available/gearstack
sudo nano /etc/nginx/sites-available/gearstack   # server_name y 127.0.0.1:PUERTO
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo certbot --nginx -d tudominio.cl -d www.tudominio.cl
sudo nginx -t && sudo systemctl reload nginx
```

### 5. TLS y dominio — variante A2 (nginx en el contenedor)

Edita `deploy/nginx.conf` y reemplaza `gearstack.tudominio.cl` por tu
dominio real (aparece en dos líneas `server_name`).

```bash
docker compose -f docker-compose.yml -f docker-compose.tls.yml build
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d

sudo mkdir -p /opt/gearstack/deploy/certs
sudo certbot certonly --webroot -w /opt/gearstack/deploy/certs \
  -d tudominio.cl -d www.tudominio.cl
sudo cp /etc/letsencrypt/live/tudominio.cl/fullchain.pem /opt/gearstack/deploy/certs/
sudo cp /etc/letsencrypt/live/tudominio.cl/privkey.pem  /opt/gearstack/deploy/certs/
docker compose -f docker-compose.yml -f docker-compose.tls.yml restart nginx
```

> El override `docker-compose.tls.yml` es el único que publica 80/443 desde
> un contenedor. **No lo uses en una VPS multi-app**: el segundo despliegue
> fallaría con `port is already allocated`.

### 6. Datos de demostración (opcional)

```bash
docker compose exec app python manage.py seed_data --items 50 --users 3
```

---

## Vía B — systemd nativo

Ver la guía completa en [`deploy/VPS-NO-DOCKER.md`](../deploy/VPS-NO-DOCKER.md).
Resumen:

```bash
sudo useradd --system --create-home --home-dir /opt/gearstack gearstack
sudo -u gearstack git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
sudo -u gearstack python -m venv .venv
sudo -u gearstack .venv/bin/pip install -r requirements.txt

cp .env.production.example .opt/gearstack/.env.production   # ajusta la ruta
sudo chmod 600 /opt/gearstack/.env.production

sudo -u gearstack .venv/bin/python manage.py migrate --noinput
sudo -u gearstack .venv/bin/python manage.py collectstatic --noinput
sudo -u gearstack .venv/bin/python manage.py createsuperuser

sudo cp deploy/gearstack.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gearstack

sudo cp deploy/nginx-site.conf /etc/nginx/sites-available/gearstack
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

---

## VPS con varias apps

Si la VPS aloja **más de una aplicación**, aplica la variante **A1** (nginx en
el host). Cada app es un proyecto Compose propio que publica solo en loopback,
y el nginx del host enruta por dominio.

```text
            nginx del host  (único, en 80/443)
           /        |          \n      app1.cl   app2.cl     app3.cl
         |        |           |
  127.0.0.1:8000  :8001       :8002
         |        |           |
   proyecto gearstack | otro | otro   (redes y volúmenes aislados)
```

Reglas que evitan los conflictos:

| Regla | Por qué |
|---|---|
| Un `COMPOSE_PROJECT_NAME` por app | Aísla contenedores, red y volúmenes |
| Un `APP_PORT` distinto por app | Evita el choque de puertos en loopback |
| Publicar solo en `127.0.0.1` | Nadie de internet alcanza el puerto de la app |
| Nunca publicar 80/443 desde un contenedor | El nginx del host los posee |
| `X-Forwarded-Proto $scheme` en el server block | Sin eso, bucle de redirecciones 301 |

Guía completa, con los archivos de ejemplo y el troubleshooting:
[`deploy/multiapps/README.md`](../deploy/multiapps/README.md).

---

## Configuración clave de producción

### `gearstack_core/settings/production.py` ya endurece:

- `DEBUG = False` fijo
- `SECURE_SSL_REDIRECT = True` (redirección a https)
- `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` — nginx debe
  enviar esa cabecera, y lo hace en los `proxy_set_header` de
  `deploy/nginx.conf`
- cookies `Secure` + `SameSite=Lax` + `HttpOnly` en sesión
- HSTS de 1 año con `includeSubDomains` y `preload`
- `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`
- `ALLOWED_HOSTS` obligatorio desde el entorno
- `DATABASE_URL` obligatorio: sin él la aplicación **no arranca**
- **`DJANGO_SECRET_KEY` obligatorio y único**: con la clave por defecto de
  desarrollo (que es pública) se podrían falsificar sesiones y tokens CSRF.
  La app **no arranca** si falta o si es ese valor por defecto
- **Content-Security-Policy** activa: los scripts inline van con *nonce*,
  `object-src` y `frame-ancestors` van en `none`, y las peticiones XHR solo
  pueden ir al propio dominio
- logs a stdout con formato

### Cache compartida (Redis)

El compose incluye un servicio `cache` (Redis 7) que guarda **solo** los
contadores de los límites de peticiones:

- No se persiste en disco (`--save ""`): los contadores son ventanas de
  tiempo, no datos.
- Memoria acotada a 64 MB con política `allkeys-lru`.
- Se publica **solo en loopback** (`127.0.0.1:${CACHE_PORT}`), nunca fuera
  del host.
- En una VPS con varias apps, cada una usa su propio `CACHE_PORT`, igual que
  `APP_PORT`.

La URL que usa la app va en `.env.production`:

```bash
REDIS_URL=redis://cache:6379/0          # con Docker Compose
REDIS_URL=redis://127.0.0.1:6379/0      # con la via systemd (Redis en el host)
```

> [!TIP]
> Para comprobar el límite con varios workers:
> `./scripts/test_rate_limits.py` (o `uv run python scripts/test_rate_limits.py`).
> El script verifica el comportamiento **y** lee el contador directamente en
> Redis: si el contador no está ahí, es que la caché no es compartida.

### Límites de peticiones (contra abuso y fuerza bruta)

| Control | Por defecto | Qué corta |
|---|---|---|
| `LOGIN_FAILURE_LIMIT` | 5 fallos por (IP, email) | Fuerza bruta contra una cuenta. El bloqueo es por **combinación**: un atacante no puede bloquear la cuenta de otra persona. |
| `LOGIN_IP_FAILURE_LIMIT` | 30 fallos por IP | Spray: probar muchas cuentas desde un mismo origen. |
| `LOGIN_EMAIL_FAILURE_LIMIT` | 20 fallos por email | Girar la IP (o falsificar `X-Forwarded-For`) contra una misma cuenta. Límite alto a propósito: bloquea 15 minutos, no indefinidamente. |
| `LOGIN_LOCKOUT_SECONDS` | 900 s | Ventana del bloqueo. |
| `WEBHOOK_RATE_LIMIT` / `WEBHOOK_RATE_WINDOW` | 60 por 60 s | Inundación del webhook público. |
| `WEBHOOK_TIMESTAMP_TOLERANCE` | 300 s | **Replay**: una notificación de pago capturada y reenviada más tarde se rechaza aunque la firma siga siendo válida. |
| `PASSWORD_RESET_IP_LIMIT` | 20 por IP y hora | Inundar de correos de reset desde un solo origen. |
| `PASSWORD_RESET_EMAIL_LIMIT` | 5 por email y hora | Mandar correos de reset a una misma cuenta sin parar. La respuesta es la misma exista o no la cuenta, así que el límite no sirve para escanear cuentas. |

Todos se pueden ajustar por entorno; los valores por defecto están en
`.env.production.example`.

> [!WARNING]
> Los contadores viven en la **caché de Django**. En producción la caché es
> **Redis** (`REDIS_URL`), que es compartida: el contador es UNO SOLO para
> todos los workers de gunicorn y el límite se respeta de verdad. Con la
> caché local (`LocMemCache`) cada worker lleva el suyo y el límite real se
> multiplica por el número de workers.
>
> `REDIS_URL` es **obligatoria en producción**: la app no arranca sin ella.
> Si Redis se cae, los contadores degradan a "sin límite" (con un aviso en
> el log) en vez de dejar sin entrar a nadie: la disponibilidad de la app
> manda sobre la protección en ese escenario.

### Correo (SMTP)

El correo es lo que hace que GearStack sea usable: sin él, un cliente que
pierde su clave no puede volver, y el alta de cuenta no avisa de nada. La app
manda tres correos: **bienvenida**, **reset de contraseña** y **aviso de
cambio de contraseña**.

En `.env.production`:

```bash
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.tu-proveedor.cl
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=usuario-del-smtp
EMAIL_HOST_PASSWORD=clave-del-smtp
EMAIL_TIMEOUT=10
DEFAULT_FROM_EMAIL=no-reply@tudominio.cl
```

> [!WARNING]
> Con el backend SMTP, **`EMAIL_HOST` es obligatoria**: si falta, la app
> **no arranca**. Es a propósito: el fallo se descubre el día que un cliente
> pierde su clave, que es el peor momento posible. Para un despliegue de
> prueba usa `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`
> (los correos salen por el log) o el backend `locmem`.

El envío **nunca tumba la petición**: si el SMTP falla, la vista sigue y el
error queda en el log. Perder un correo es malo; perder un alta de cuenta o
un reset es peor.

El remitente (`DEFAULT_FROM_EMAIL`) debe ser del mismo dominio que
`SITE_URL`, y ese dominio necesita registros **SPF y DKIM** en el
proveedor: sin ellos los correos caen en la carpeta de spam y el reset
parece no funcionar.

El enlace del reset se arma con `SITE_URL` si está definido; si no, con el
host de la petición (que en producción Django valida contra
`ALLOWED_HOSTS`, así que no se puede envenenar con la cabecera `Host`).

### Cosas que debes hacer tú

1. **`ALLOWED_HOSTS`**: pon tu dominio real, sin `*`.
2. **`CSRF_TRUSTED_ORIGINS`**: debe ir con esquema `https`. Si te falta,
   los formularios POST devolverán **403** en el navegador.
3. **Proxy headers**: nginx debe enviar `X-Forwarded-Proto`. Sin eso, Django
   cree que la petición es http y responde 301 en bucle.
4. **`SECRET_KEY`**: única por entorno. Rotarla invalida sesiones y CSRF.
5. **Base de datos**: `gearstack` debe usar `md5` o `scram-sha-256`
   (Postgres 16 por defecto).
6. **Correo**: revisa que el SPF y el DKIM del dominio estén configurados en
   el proveedor de SMTP. Sin ellos los correos caen en spam y el reset de
   contraseña parece no funcionar.

---

## Checklist de verificación

Ejecuta `./scripts/verify_deploy.sh` en el servidor (carga
`.env.production` y corre los chequeos con los settings de producción):

```bash
cd /opt/gearstack
./scripts/verify_deploy.sh
```

El script corre:

1. `manage.py check --deploy` — sin avisos de seguridad.
2. `manage.py migrate --check` — no hay migraciones pendientes.
3. `manage.py showmigrations` — estado de cada app.
4. `manage.py collectstatic --clear` — estáticos + manifiesto WhiteNoise.
5. `manage.py test` — suite completa.
6. Conexión real a PostgreSQL y conteo de registros.

### Comprobaciones manuales

```bash
curl -I https://tudominio.cl/health/          # 200
curl -s https://tudominio.cl/health/           # status: ok
curl -sI https://tudominio.cl/static/css/app.<hash>.css   # 200 + gzip + immutable
```

Cabeceras que deben verse en la respuesta:

```
Strict-Transport-Security: max-age=31536000; includeSubDomains; preload
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
Referrer-Policy: same-origin
Set-Cookie: csrftoken=...; SameSite=Lax; Secure
```

Prueba funcional: crear una cuenta, agregar un ítem, comprobar que aparece en
el listado, que la búsqueda en vivo filtra y que el CSV se descarga.

### Webhook de pago

Con el servidor ya desplegado, apunta el proveedor a
`https://tudominio.cl/billing/webhook/` y pega el mismo
`BILLING_WEBHOOK_SECRET` en el panel del proveedor. Una respuesta **400**
significa que la firma no coincide (revisa el secreto); **200** con
`{"status": "ok"}` significa que el plan se activó.

---

## Operación

### Tareas periódicas (cron)

Dos comandos, ambos diarios. El primero **baja a free** las suscripciones cuyo
periodo pagado vencio (y avisa al titular por correo); el segundo **avisa**
antes de que venzan, que es la ventana para renovar.

```bash
# 06:10 cada dia
uv run python manage.py expire_subscriptions
# 06:20 cada dia
uv run python manage.py notify_expiring_subscriptions --days 7
```

En Docker Compose, con `docker compose exec app`:

```cron
10 6 * * * cd /srv/gearstack && docker compose exec -T app python manage.py expire_subscriptions
20 6 * * * cd /srv/gearstack && docker compose exec -T app python manage.py notify_expiring_subscriptions --days 7
```

> [!IMPORTANT]
> Sin el cron, un plan Pro pagado se queda activo para siempre (o se apaga
> sin avisar). Con `expire_subscriptions` corriendo, el corte es real; con
> `notify_expiring_subscriptions`, el cliente se entera antes y puede
> renovar.

### Logs

```bash
docker compose logs -f app          # Docker
sudo journalctl -u gearstack -f     # systemd
```

### Backup de PostgreSQL

```bash
docker compose exec -T db pg_dump -U gearstack gearstack > backup-$(date +%F).sql
```

### Actualizar

```bash
cd /opt/gearstack
git pull
docker compose build
docker compose run --rm app python manage.py migrate --noinput
docker compose up -d
```

### Rollback

```bash
docker compose run --rm app python manage.py migrate <migracion_anterior>
```

---

## Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| 301 en bucle | Falta `X-Forwarded-Proto` en nginx | Usa los `proxy_set_header` de `deploy/nginx.conf` |
| 403 en los formularios | `CSRF_TRUSTED_ORIGINS` mal configurado | Debe incluir el origen **https** del dominio |
| 500 al arrancar | `DATABASE_URL` ausente o base inaccesible | Revisa `.env.production` y `docker compose logs db` |
| 404 en los estáticos | `collectstatic` sin ejecutar | `docker compose run --rm app python manage.py collectstatic --noinput` |
| `DisallowedHost` | `ALLOWED_HOSTS` no incluye el dominio | Añádelo separado por comas |
| Webhook siempre 400 | Secreto distinto al del proveedor | Copia el `BILLING_WEBHOOK_SECRET` exacto |
| CSS sin estilos | Falta el CSS compilado en la imagen | El CSS va **compilado y versionado** (`static/css/tailwind.css` + `static/css/app.css`); no hay CDN. Si cambias clases, recompila con `npm install && npm run css` y vuelve a construir la imagen |
