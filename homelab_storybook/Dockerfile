# syntax=docker/dockerfile:1.7
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.13-alpine3.22
FROM ${BUILD_FROM}

ARG BUILD_ARCH
ARG BUILD_VERSION

LABEL io.hass.arch="${BUILD_ARCH}" \
      io.hass.type="app" \
      io.hass.version="${BUILD_VERSION}" \
      org.opencontainers.image.title="HomeLab Storybook" \
      org.opencontainers.image.description="Automatic documentation and change journal for Home Assistant" \
      org.opencontainers.image.source="https://github.com/pol4rfuchs/ha-apps"

COPY requirements.txt /tmp/requirements.txt

RUN apk add --no-cache ca-certificates && \
    python3 -m pip install --no-cache-dir -r /tmp/requirements.txt && \
    rm -f /tmp/requirements.txt

COPY backend /app/backend
COPY frontend/dist /app/frontend
COPY rootfs /

# The code folder is read only under AppArmor, so Python must not need to write bytecode there at run time.
RUN python3 -m compileall -q /app/backend

RUN chmod +x \
      /etc/s6-overlay/s6-rc.d/storybook/run \
      /etc/s6-overlay/s6-rc.d/storybook/finish

WORKDIR /app
EXPOSE 8600

# Exec form (no shell); a failed request raises and exits 1 = unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8600/api/v1/health', timeout=4)"]
