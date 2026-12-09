# Despliegue en VPS sin Docker (gunicorn + systemd + nginx + PostgreSQL)

Esta es la via recomendada si ya tienes una VPS con acceso root y prefieres
controlar el stack con systemd en vez de Docker.

## 1. Dependencias del sistema

### Arch / CachyOS

```bash
sudo pacman -S postgresql python
sudo systemctl enable --now postgresql
```

### Debian / Ubuntu

```bash
sudo apt update
sudo apt install -y postgresql python3-venv nginx
sudo systemctl enable --now postgresql
```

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
