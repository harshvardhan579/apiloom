FROM python:3.11-slim@sha256:90744cff8f32887f075c47d747a173ff333e9e98801667af93c357fa9f5e28ff AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system apiloom && useradd --system --gid apiloom --home-dir /app apiloom

COPY requirements.lock ./
RUN pip install --require-hashes -r requirements.lock

COPY --chown=apiloom:apiloom app ./app
COPY --chown=apiloom:apiloom alembic.ini ./alembic.ini
COPY --chown=apiloom:apiloom migrations ./migrations

USER apiloom
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
