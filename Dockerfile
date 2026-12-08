# Stage 1: Build frontend into a self-contained offline bundle
FROM node:22-alpine AS ui-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --ignore-scripts || npm install --ignore-scripts
COPY frontend/ ./
RUN npm run build

# Stage 2: Minimal Python 3.12 runtime (zero pip packages, 100% offline)
FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RAYPACKET_HOST=0.0.0.0 \
    RAYPACKET_PORT=8080 \
    RAYPACKET_DATA_DIR=/data

WORKDIR /app

RUN adduser -D -u 10001 raypacket \
    && mkdir -p /data \
    && chown -R raypacket:raypacket /data /app

COPY --chown=raypacket:raypacket app.py ./
COPY --chown=raypacket:raypacket raypacket ./raypacket
COPY --from=ui-builder --chown=raypacket:raypacket /build/raypacket/web ./raypacket/web

USER raypacket

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

CMD ["python", "app.py"]
