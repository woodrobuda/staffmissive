# Pinned by digest (python:3.12-slim-bookworm, 2026-10-28). Dependabot keeps this current.
FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production
WORKDIR /srv/staffmissive

COPY requirements.txt .
RUN pip install --require-hashes --no-deps -r requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY staffmissive ./staffmissive

RUN useradd --system --no-create-home --uid 10001 --shell /usr/sbin/nologin app \
    && chown -R root:root /srv/staffmissive && chmod -R a-w /srv/staffmissive
USER 10001:10001

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]

# Run migrations separately (see docs/DEPLOYMENT.md): docker compose run --rm migrate
CMD ["uvicorn", "staffmissive.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--no-server-header", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1", "--no-access-log"]
