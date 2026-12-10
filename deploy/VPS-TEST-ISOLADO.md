# Stack de PRUEBAS aislado en la VPS

Este documento describe un **banco de pruebas**, no un despliegue. La app
queda en un proyecto de Compose propio, publicada **solo en loopback**, sin
dominio, sin DNS, sin TLS y sin tocar el nginx del host ni el servicio que ya
corre en esa VPS. Nada de esto queda indexado ni accesible desde internet: la
unica forma de entrar es un tunel SSH desde el equipo del dueno.

El despliegue real (dominio, TLS, credenciales de pago, SII) se hace DESPUES
de que la infraestructura este lista: ver la seccion final.

---

## 1. Que se toca y que no

| Se toca | No se toca |
|---|---|
| Proyecto Compose `gearstack-test` | nginx del host (80/443) |
| Puerto de loopback `127.0.0.1:8010` | server blocks de nginx |
| Puerto de loopback `127.0.0.1:6380` (Redis) | contenedores de otras apps |
| Volumen `gearstack-test_pgdata` | volumenes de otras apps |
| PostgreSQL y Redis propios | bases de datos de otras apps |
| Directorio `/opt/gearstack-test` | `/opt/<otra app>` |

Las tres reglas que sostienen el aislamiento:

1. **Nombre de proyecto distinto** (`COMPOSE_PROJECT_NAME=gearstack-test`):
   es lo que separa contenedores, redes y volumenes.
2. **Puertos distintos y en loopback**: `127.0.0.1:8010` no es alcanzable
   desde internet. Nadie de fuera llega directo a la app.
3. **Sin nginx en el contenedor**: el override `docker-compose.tls.yml` (el
   unico que publica 80/443) NO se usa aqui.

---

## 2. Requisitos

- Docker con el plugin de compose.
- Acceso SSH con clave (ver seccion 3).
- `git` y python3 en la VPS (para generar los secretos del stack de pruebas).

---

## 3. Acceso SSH con clave

La clave publica de este equipo es:

```text
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGX1dzMcxh4yjDXCQmqErl6dnR1qCmprf/CwTS4xAjmk gearstack-vps@paionerch
```

Para instalarla en la VPS (con el password root, desde el panel del
proveedor o por consola):

```bash
mkdir -p /root/.ssh && chmod 700 /root/.ssh
echo 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGX1dzMcxh4yjDXCQmqErl6dnR1qCmprf/CwTS4xAjmk gearstack-vps@paionerch' >> /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
```

Despues, desde el equipo:

```bash
ssh gearstack-vps 'echo acceso ok'
```

El bloque `Host gearstack-vps` ya esta en `~/.ssh/config` de este equipo
(apunta a `162.35.40.41` con `~/.ssh/id_ed25519_gearstack_vps`).

> **Pendiente de seguridad**: la clave root de la VPS estaba anotada en texto
> plano en el vault (`daily/avas vps.md`). Conviene **rotar esa clave** y
> dejar la de arriba como unica via de acceso.

---

## 4. Levantar el stack de pruebas

En la VPS:

```bash
git clone --branch main git@github.com:KmodeException/gearstack.git /opt/gearstack-test
cd /opt/gearstack-test
./scripts/vps_test_stack.sh up
```

El script:

- comprueba que los puertos 8010 y 6380 esten libres y aborta si no;
- genera `.env` y `.env.production` con valores **descartables** (secretos
  nuevos, sin credenciales reales de pago ni de correo);
- construye la imagen, aplica migraciones y siembra datos de prueba;
- levanta db + cache + app.

Para customizinglo:

```bash
APP_PORT=8011 CACHE_PORT=6381 ./scripts/vps_test_stack.sh up
```

### Desde el equipo

La app se ve por tunel SSH (no hay dominio, no hay TLS):

```bash
ssh -N -L 8010:127.0.0.1:8010 gearstack-vps
# y en otra terminal:
open http://127.0.0.1:8010/
```

---

## 5. Pruebas dentro del stack

La suite completa se corre contra el PostgreSQL y el Redis del propio stack:

```bash
cd /opt/gearstack-test
./scripts/vps_test_stack.sh test
```

Eso ejecuta `manage.py test` dentro del contenedor: los tests usan base de
datos real y la cache compartida, que es donde aparecen los problemas que
en local con SQLite no se ven.

Otros comandos:

```bash
./scripts/vps_test_stack.sh status   # estado y puertos
./scripts/vps_test_stack.sh logs     # logs de la app
./scripts/vps_test_stack.sh down     # apaga y borra SOLO este stack
```

`down` ejecuta `docker compose down --volumes` con el proyecto
`gearstack-test`: no toca los volumenes ni los contenedores de las demas
apps.

---

## 6. Lo que NO se hace aqui

- **No hay dominio ni registro DNS**: la app no se indexa.
- **No hay certificado**: el TLS lo pone el nginx del host en el deploy real.
- **No hay credenciales reales** de Flow, Mercado Pago ni SMTP: los webhooks
  se prueban contra la replica local de la API (ver
  `billing/test_checkout.py`).
- **No hay `ALLOW_MANUAL_PRO_ACTIVATION`**: el plan Pro se activa solo con
  un pago confirmado.

---

## 7. Cuando este lista la infraestructura, como se inicia el deploy real

El orden es el de `docs/DEPLOY.md`, con la topologia multi-app de
`deploy/multiapps/README.md` (esa VPS ya tiene otra app):

### 7.1 Antes de tocar el servidor

1. **Inicio de actividades en el SII** (Circular 38 / Ley 21.713): requisito
   legal para cobrar desde el 01-10-2025. Es lo que mas tarda.
2. Cuenta en **Flow.cl** (o Mercado Pago) con el producto o plan creado y el
   secreto del webhook a mano.
3. Credenciales de **SMTP**.
4. **Dominio** definido y DNS apuntando a la IP de la VPS.
5. Rotar la clave root expuesta en el vault.

### 7.2 Servidor

```bash
sudo useradd --system --create-home --home-dir /opt/gearstack gearstack
sudo -u gearstack git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
cp .env.production.example .env.production   # con los valores REALES
sudo chmod 600 .env.production
```

Valores que **no** pueden quedar sin configurar:

| Variable | De donde sale |
|---|---|
| `DJANGO_SECRET_KEY` | `python3 -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `ALLOWED_HOSTS` | el dominio, sin `*` |
| `CSRF_TRUSTED_ORIGINS` | `https://` + el dominio (con esquema, si no: 403) |
| `DATABASE_URL` | `postgres://gearstack:<pw>@127.0.0.1:5432/gearstack` |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` |
| `BILLING_WEBHOOK_SECRET` | el panel del proveedor |
| `BILLING_FLOW_API_KEY` / `BILLING_FLOW_SECRET_KEY` | el panel de Flow |
| `BILLING_PRO_PRICE_AMOUNT` | el monto real del plan (9990 por defecto) |
| `BILLING_SUCCESS_URL` | `https://<dominio>/billing/upgrade/` |
| `EMAIL_*` | el SMTP |

### 7.3 PostgreSQL y Redis

```bash
sudo -u postgres psql << 'SQL'
CREATE USER gearstack WITH PASSWORD '<PASSWORD_FUERTE>';
CREATE DATABASE gearstack OWNER gearstack;
ALTER DATABASE gearstack SET timezone TO 'America/Santiago';
SQL
```

### 7.4 App

Si se usa Docker (proyecto propio, `COMPOSE_PROJECT_NAME=gearstack`,
`APP_PORT=8000`): ver `docs/DEPLOY.md` via A1.

Si se usa systemd nativo: `deploy/VPS-NO-DOCKER.md` + `deploy/gearstack.service`.

### 7.5 nginx del host (unico dueno de 80/443)

```bash
sudo cp deploy/multiapps/nginx-gearstack.conf /etc/nginx/sites-available/gearstack
sudo nano /etc/nginx/sites-available/gearstack   # server_name y 127.0.0.1:PUERTO
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

### 7.6 TLS

```bash
sudo certbot --nginx -d tudominio.cl -d www.tudominio.cl
```

### 7.7 Verificacion

```bash
cd /opt/gearstack
./scripts/verify_deploy.sh
curl -sI https://tudominio.cl/health/                  # 200
curl -sI https://tudominio.cl/static/css/app.<hash>.css  # 200 + gzip + immutable
```

### 7.8 Prueba de pago real

Es el paso que mas se salta la gente:

1. En el panel de Flow, apuntar la notificacion a
   `https://<dominio>/billing/webhook/`.
2. Pegar el mismo secreto en el panel y en `BILLING_WEBHOOK_SECRET`.
3. Pagar con tarjeta de prueba.
4. Verificar que el workspace quedo en Pro y que la suscripcion quedo activa.
5. Verificar que una firma invalida devuelve **400** y que una firma valida
   sin credenciales devuelve **503**.

### 7.9 Expiracion de suscripciones

El comando `expire_subscriptions` baja a free las suscripciones cuyo periodo
pagado vencio. Va en cron:

```bash
sudo crontab -e
# cada hora:
0 * * * * cd /opt/gearstack && docker compose run --rm app python manage.py expire_subscriptions
```
