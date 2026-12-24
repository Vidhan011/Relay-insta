FROM node:22-bookworm-slim AS web
WORKDIR /build
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
ARG VITE_RELAY_ENV
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt ./
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/relay-browsers CLOAKBROWSER_CACHE_DIR=/opt/relay-browser
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 xvfb xauth x11vnc novnc websockify xprintidle fonts-liberation && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && useradd --system --uid 10001 relay \
    && useradd --system --uid 10002 desktop \
    && install -d -m 700 -o desktop -g desktop /opt/relay-desktop-browser \
    && install -d -m 700 -o relay -g relay /opt/relay-browser \
    && install -d -o relay -g relay /data
COPY relay/ ./relay/
COPY --from=web /build/dist ./web/dist/
USER relay
ENV RELAY_HOST=0.0.0.0 RELAY_DATA=/data RELAY_PORT=8765 PYTHONUNBUFFERED=1
EXPOSE 8765
CMD ["sh", "-c", "if [ -n \"$RAILWAY_PROJECT_ID\" ]; then exec python -m relay.cloud; else exec python -m relay.app; fi"]
