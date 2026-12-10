# Despliegue en VPS sin Docker (gunicorn + systemd + nginx + PostgreSQL)

Esta es la via recomendada si ya tienes una VPS con acceso root y prefieres
controlar el stack con systemd en vez de Docker.

## 1. Dependencias del sistema

### Arch / CachyOS

```bash
sudo pacman -S postgresql python redis
sudo systemctl enable --now postgresql
sudo systemctl enable --now redis
```

### Debian / Ubuntu

```bash
sudo apt update
sudo apt install -y postgresql python3-venv nginx redis-server
sudo systemctl enable --now postgresql
sudo systemctl enable --now redis-server
```

### Redis (la cache compartida de los limites de peticiones)

Redis **no es opcional en produccion**: es lo que hace que los contadores de
intentos de login y de notificaciones del webhook sean uno solo para todos los
workers de gunicorn. Con la cache local de Django cada worker lleva el suyo y
el limite real se multiplica por el numero de workers.

Redis solo guarda contadores con vencimiento automatico, asi que no necesita
persistir nada. Se ajusta en su archivo de configuracion (NO con un override
de `ExecStart`, que dejaria fuera el resto de la configuracion):

```bash
sudo nano /etc/redis.conf
```

```ini
bind 127.0.0.1
protected-mode yes
save ""
appendonly no
maxmemory 64mb
maxmemory-policy allkeys-lru
```

```bash
sudo systemctl restart redis
redis-cli ping
```

`save ""` desactiva el snapshot en disco y `appendonly no` el log de
operaciones: Redis no escribe nada en el disco, porque los contadores son
ventanas de tiempo, no datos.

## 2. PostgreSQL: crear la base y el usuario

```bash
sudo -u postgres psql <<'SQL'
CREATE USER gearstack WITH PASSWORD 'CAMBIAR_ESTA_CLAVE';
CREATE DATABASE gearstack OWNER gearstack;
ALTER DATABASE gearstack SET timezone TO 'America/Santiago';
SQL
```

## 3. Codigo y usuario de servicio

```bash
sudo useradd --system --create-home --home-dir /opt/gearstack --shell /bin/bash gearstack
sudo -u gearstack git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
sudo -u gearstack python -m venv .venv
sudo -u gearstack .venv/bin/pip install --upgrade pip
sudo -u gearstack .venv/bin/pip install -r requirements.txt
```

## 4. Variables de entorno

```bash
cp .env.production.example /opt/gearstack/.env.production
sudo nano /opt/gearstack/.env.production
chmod 600 /opt/gearstack/.env.production
chown gearstack:gearstack /opt/gearstack/.env.production
```

En esta via Redis corre en el host, asi que la variable queda:

```bash
REDIS_URL=redis://127.0.0.1:6379/0
```

(Con Docker Compose el host es el servicio `cache`:
`REDIS_URL=redis://cache:6379/0`.)

Sin `REDIS_URL` la app **no arranca**: es una variable obligatoria en
produccion.

## 5. Migraciones, estaticos y superusuario

```bash
cd /opt/gearstack
sudo -u gearstack .venv/bin/python manage.py migrate --noinput
sudo -u gearstack .venv/bin/python manage.py collectstatic --noinput
sudo -u gearstack .venv/bin/python manage.py createsuperuser
```

## 6. Servicio systemd

```bash
sudo cp deploy/gearstack.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gearstack
sudo systemctl status gearstack
```

## 7. Nginx y TLS

```bash
sudo cp deploy/nginx-site.conf /etc/nginx/sites-available/gearstack
# edita server_name y las rutas del certificado
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

Certificado con certbot:

```bash
sudo certbot --nginx -d tudominio.cl -d www.tudominio.cl
```

## 8. Verificacion

```bash
curl -I https://tudominio.cl/health/
curl -s https://tudominio.cl/health/
```

## 9. Actualizar el codigo

```bash
cd /opt/gearstack
sudo -u gearstack git pull
sudo -u gearstack .venv/bin/pip install -r requirements.txt
sudo -u gearstack .venv/bin/python manage.py migrate --noinput
sudo -u gearstack .venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart gearstack
```
