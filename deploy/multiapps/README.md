# GearStack en una VPS con varias apps

Este directorio describe la topologia recomendada cuando la VPS aloja **mas de
una aplicacion** (por ejemplo GearStack + otra app + un panel, etc.).

## El problema que resuelve

Si cada app publica los puertos 80/443 del host, la segunda app que se
instale falla con `port is already allocated`. Si todas comparten un unico
contenedor nginx, las apps se pisan entre si y un reinicio de una tumba a la
otra.

La solucion es separar en dos planos:

```
            host:443
                |
        nginx del host  (unico, en el host)
        /        |         \
   app1.cl   app2.cl    app3.cl
        |        |         |
   127.0.0.1:8000  127.0.0.1:8001  127.0.0.1:8002
        |        |         |
   proyecto   proyecto   proyecto
   compose    compose    compose
   "app1"     "app2"     "app3"
     |           |          |
   red A       red B      red C     (redes aisladas)
   vol A       vol B      vol C     (volumenes con nombre)
```

- **nginx vive en el host**: un solo dueño de 80/443, enruta por `server_name`.
- **cada app es un proyecto Compose propio**: red, volumen, contenedores y
  puertos independientes. `docker compose down` de una no toca a las otras.
- **la app solo escucha en loopback** (`127.0.0.1:PUERTO`): ni siquiera es
  accesible desde la red publica de la VPS.

## Puesta en marcha

### 1. Puerto unico por app

En el `.env` de cada app (el que lee Compose para interpolar variables):

```
COMPOSE_PROJECT_NAME=gearstack
POSTGRES_DB=gearstack
POSTGRES_USER=gearstack
POSTGRES_PASSWORD=...
APP_PORT=8000
```

La segunda app usaria `COMPOSE_PROJECT_NAME=otraapp`, `APP_PORT=8001`, su
propio `POSTGRES_PASSWORD` y su propio `.env.production`. Los nombres de
proyecto son lo que evita que se pisen los contenedores y los volumenes.

### 2. Instalar la app

```bash
git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
cp .env.production.example .env.production   # completalo
chmod 600 .env.production
docker compose build
docker compose up -d
docker compose exec app python manage.py createsuperuser
```

### 3. Enrutar el dominio

Copia el server block de este directorio, cambia el `server_name` y el puerto:

```bash
sudo cp deploy/multiapps/nginx-gearstack.conf /etc/nginx/sites-available/gearstack
sudo nano /etc/nginx/sites-available/gearstack   # server_name y 127.0.0.1:PUERTO
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

### 4. TLS

```bash
sudo certbot --nginx -d tudominio.cl -d www.tudominio.cl
```

Cada dominio tiene su propio server block y su propio certificado. `certbot`
los gestiona de forma independiente; no hace falta un volumen de certbot
compartido.

## Reglas para que esto no se rompa

| Regla | Por que |
|---|---|
| Un `COMPOSE_PROJECT_NAME` por app | Aísla contenedores, redes y volumenes |
| Un `APP_PORT` distinto por app | Evita el choque de puertos en loopback |
| La app publica solo en `127.0.0.1` | Nadie de internet llega directo al puerto |
| Nunca publiques 80/443 desde un contenedor | El nginx del host los posee |
| Un solo `server_name` por server block | nginx enruta por `Host` |
| `X-Forwarded-Proto $scheme` obligatorio | Sin eso, bucle de redirecciones 301 |
| `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` con https | Sin el esquema, 403 en formularios |

## Operación diaria

```bash
# Estado de todas las apps
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

# Logs de una sola app
docker compose logs -f app

# Actualizar una app sin tocar las demas
cd /opt/gearstack && git pull && docker compose build && docker compose up -d

# Backup de la base de datos de una app
docker compose exec -T db pg_dump -U gearstack gearstack | gzip > ~/backups/gearstack-$(date +%F).sql.gz

# Espacio en disco (lo que más se llena: imagenes y volumenes)
docker system df
docker image prune -a --filter "until=168h"
```

## Si algo falla

| Sintoma | Causa tipica | Solucion |
|---|---|---|
| `port is already allocated` | Dos apps publicando 80/443 | Quita el servicio `nginx` del contenedor; deja que el nginx del host enrute |
| `502 Bad Gateway` | gunicorn escuchando en 127.0.0.1 dentro del contenedor | `GUNICORN_BIND=0.0.0.0:8000` (ya viene en el compose) |
| Loop de redirecciones 301 | Falta `X-Forwarded-Proto` | Agregarla en el server block |
| 403 en los formularios | `CSRF_TRUSTED_ORIGINS` sin `https` | Corregir la variable y reiniciar |
| `DisallowedHost` | `ALLOWED_HOSTS` no incluye el dominio | Corregir la variable y reiniciar |
