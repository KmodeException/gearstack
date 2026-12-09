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

# libpq5 es necesario para psycopg (PostgreSQL) en tiempo de ejecucion.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Los estaticos se compilan en build time con un SECRET_KEY descartable:
# el manifiesto de WhiteNoise depende solo de los archivos estaticos.
RUN DJANGO_SETTINGS_MODULE=gearstack_core.settings.production \
    DJANGO_SECRET_KEY=build-time-placeholder-not-a-real-secret \
    DATABASE_URL=sqlite:////tmp/build.sqlite3 \
    ALLOWED_HOSTS=localhost \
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

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=builder /app /app

# Usuario no root
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/ || exit 1

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "gearstack_core.wsgi:application", "--config", "gunicorn.conf.py"]
