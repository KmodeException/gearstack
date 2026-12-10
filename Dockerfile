# syntax=docker/dockerfile:1
#
# GearStack - imagen de produccion.
#
# Stage 1: instala dependencias y compila los estaticos (collectstatic).
# Stage 2: imagen final minima, sin herramientas de build, usuario no root.
#
# Construir:  docker build -t gearstack:latest .
# Ejecutar:   docker run --env-file .env.production -p 8000:8000 gearstack:latest

# ---------------------------------------------------------------------------
# Stage 1 - builder
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Sin build-essential ni libpq-dev: psycopg-binary trae wheels precompiladas
# con su propio libpq. El builder no necesita apt: build mas rapido en la
# VPS y menos superficie de ataque en la imagen.
#
# Todo se instala en un venv que luego se copia tal cual al runtime: asi las
# dependencias se descargan UNA sola vez.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Los estaticos se compilan en build time con un SECRET_KEY descartable:
# el manifiesto de WhiteNoise depende solo de los archivos estaticos.
# REDIS_URL es un placeholder: collectstatic no se conecta a Redis, pero los
# settings de produccion exigen que la variable exista.
RUN DJANGO_SETTINGS_MODULE=gearstack_core.settings.production \
    DJANGO_SECRET_KEY=build-time-placeholder-not-a-real-secret \
    DATABASE_URL=sqlite:////tmp/build.sqlite3 \
    ALLOWED_HOSTS=localhost \
    REDIS_URL=redis://localhost:6379/0 \
    python manage.py collectstatic --noinput

# ---------------------------------------------------------------------------
# Stage 2 - runtime
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=gearstack_core.settings.production

WORKDIR /app

# Sin apt en runtime: psycopg-binary ya incluye libpq y el healthcheck usa
# el propio Python en vez de curl (esta imagen no trae curl).
# El venv del builder se copia entero: no se reinstala nada.
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY --from=builder /app /app

# Usuario no root
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,sys,urllib.request; h=(os.environ.get('ALLOWED_HOSTS') or 'localhost').split(',')[0].strip(); r=urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/health/',headers={'Host':h}),timeout=4); sys.exit(0 if r.status==200 else 1)"

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "gearstack_core.wsgi:application", "--config", "gunicorn.conf.py"]
