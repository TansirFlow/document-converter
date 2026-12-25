FROM node:22-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    DATA_DIR=/data \
    TMPDIR=/data/tmp \
    FRONTEND_DIST=/app/frontend/dist

WORKDIR /app
RUN groupadd --system docflow && useradd --system --gid docflow --home-dir /data --shell /usr/sbin/nologin docflow

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist
RUN mkdir -p /data/tmp && chown -R docflow:docflow /data
USER docflow

EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import sys, urllib.request; resp = urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3); code = resp.getcode(); resp.close(); sys.exit(0 if code == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*", "--no-server-header", "--timeout-graceful-shutdown", "30"]
