# Despliegue de GearStack

Guía de despliegue para una VPS. Cubre las dos vías disponibles:

- **[Vía A — Docker Compose](#vía-a--docker-compose)**: app + PostgreSQL +
  nginx en contenedores. Recomendada si quieres replicar el entorno tal cual.
- **[Vía B — systemd nativo](#vía-b--systemd-nativo)**: gunicorn + systemd +
  PostgreSQL + nginx directamente en el host. Detalle en
  [`deploy/VPS-NO-DOCKER.md`](../deploy/VPS-NO-DOCKER.md).

> **Estado de la verificación**: el bundle de despliegue fue validado de forma
> cerrada en local con el stack real (Django 6.0 + gunicorn + WhiteNoise +
> PostgreSQL 16), incluida la cabecera `X-Forwarded-Proto` que usa nginx.
> Lo que **no** pudo verificarse localmente fue la construcción de la imagen
> Docker, porque esta máquina no tiene Docker instalado. Revisa la sección
> [Checklist de verificación](#checklist-de-verificación) antes de dar por
> bueno el deploy.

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

### 1. Preparar el servidor

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
sudo systemctl enable --now docker
```

### 2. Clonar y configurar

```bash
git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
cp .env.production.example .env.production
sudo nano .env.production          # completa los valores
sudo chmod 600 .env.production
```

En `.env.production` **obligatorio**:

- `DJANGO_SECRET_KEY` — genera una con
  `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`
- `POSTGRES_PASSWORD` — contraseña de la base (la usa el servicio `db`)
- `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` — con tu dominio **https**
- `BILLING_WEBHOOK_SECRET` — el secreto que entrega el proveedor de pagos

### 3. Nginx y dominio

Edita `deploy/nginx.conf` y reemplaza `gearstack.tudominio.cl` por tu
dominio real (aparece en dos líneas `server_name`).

### 4. Construir y levantar

```bash
cd /opt/gearstack
docker compose build
docker compose up -d db
docker compose run --rm app python manage.py migrate --noinput
docker compose run --rm app python manage.py createsuperuser
docker compose up -d
docker compose ps
```

### 5. Certificado TLS

```bash
sudo mkdir -p /opt/gearstack/deploy/certs
docker compose run --rm --entrypoint sh app -c "true"   # ensure image present
sudo certbot certonly --webroot -w /opt/gearstack/deploy/certs \
  -d tudominio.cl -d www.tudominio.cl
# copia los archivos al volumen de nginx
sudo cp /etc/letsencrypt/live/tudominio.cl/fullchain.pem /opt/gearstack/deploy/certs/
sudo cp /etc/letsencrypt/live/tudominio.cl/privkey.pem  /opt/gearstack/deploy/certs/
docker compose restart nginx
```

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
- logs a stdout con formato

### Cosas que debes hacer tú

1. **`ALLOWED_HOSTS`**: pon tu dominio real, sin `*`.
2. **`CSRF_TRUSTED_ORIGINS`**: debe ir con esquema `https`. Si te falta,
   los formularios POST devolverán **403** en el navegador.
3. **Proxy headers**: nginx debe enviar `X-Forwarded-Proto`. Sin eso, Django
   cree que la petición es http y responde 301 en bucle.
4. **`SECRET_KEY`**: única por entorno. Rotarla invalida sesiones y CSRF.
5. **Base de datos**: `gearstack` debe usar `md5` o `scram-sha-256`
   (Postgres 16 por defecto).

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
| CSS sin estilos | El CDN de Tailwind está bloqueado | El CSS local vive en `static/css/app.css`; compila Tailwind si quites el CDN |
