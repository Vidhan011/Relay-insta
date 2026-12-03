FROM node:22-bookworm-slim AS web
WORKDIR /build
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 relay \
    && install -d -o relay -g relay /data
COPY relay/ ./relay/
COPY --from=web /build/dist ./web/dist/
USER relay
ENV RELAY_HOST=0.0.0.0 RELAY_DATA=/data RELAY_PORT=8765 PYTHONUNBUFFERED=1
EXPOSE 8765
CMD ["python", "-m", "relay.app"]
