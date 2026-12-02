# TRACER v2: FastAPI backend (backend-v2) serving the built React frontend (frontend-v2).

# ---- Frontend build ----
FROM node:22.12-slim AS frontend
WORKDIR /build/frontend-v2
COPY frontend-v2/package.json frontend-v2/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend-v2/ ./
RUN npm run build

# ---- Runtime ----
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TRACER_FRONTEND_DIST=/app/frontend-v2/dist \
    TRACER_HEALTH_SNAPSHOT=/var/lib/tracer/tracer-health.json

RUN groupadd --system --gid 1000 tracer \
 && useradd --system --uid 1000 --gid tracer --home-dir /app --shell /usr/sbin/nologin tracer

WORKDIR /app
COPY backend-v2/ /tmp/backend-v2/
RUN pip install /tmp/backend-v2 && rm -rf /tmp/backend-v2

COPY --from=frontend /build/frontend-v2/dist /app/frontend-v2/dist

RUN install -d -o tracer -g tracer -m 0750 /var/lib/tracer

USER 1000:1000
EXPOSE 8000

CMD ["uvicorn", "tracer_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
