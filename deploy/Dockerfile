# pramanix-app image: one image for web (daphne, ASGI), worker and beat (v2 doc 10).
# Build from the repository root:  docker build -f deploy/Dockerfile -t pramanix-app:0.1.0 .
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=pramanix.settings

# WeasyPrint needs Pango/HarfBuzz; pg_dump (postgresql-client) for export_tenant; libpq for psycopg fallbacks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 libffi8 libjpeg62-turbo \
        fonts-dejavu-core fonts-noto-core shared-mime-info \
        postgresql-client libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system pmx && useradd --system --gid pmx --home /app --shell /usr/sbin/nologin pmx
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

COPY . /app
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput \
    && mkdir -p /app/media /app/exports \
    && chown -R pmx:pmx /app/media /app/exports /app/staticfiles

USER pmx
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS -H "Host: ${PRAMANIX_CANDIDATE_HOST:-localhost}" http://127.0.0.1:8000/health || exit 1

# Default: web. Worker and beat override the command in docker-compose.yml.
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "--proxy-headers", "pramanix.asgi:application"]
