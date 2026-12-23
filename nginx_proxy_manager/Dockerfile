ARG BUILD_VERSION
FROM jc21/nginx-proxy-manager:2.17.1

ARG BUILD_ARCH
ARG BUILD_VERSION

LABEL \
    io.hass.name="Nginx Proxy Manager" \
    io.hass.description="Manage Nginx reverse proxies with a clean UI, SSL and HA-native integration." \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.type="app" \
    io.hass.version="${BUILD_VERSION}" \
    org.opencontainers.image.source="https://github.com/pol4rfuchs/ha-apps"

# ── jq to read the app options; smoke test of the upstream binaries ─────────────
RUN apt-get update \
    && apt-get install -y --no-install-recommends jq \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && nginx -v \
    && certbot --version

# ── HA Wrapper Entrypoint ─────────────────────────────────────────────────────
COPY run.sh /usr/local/bin/ha-entrypoint.sh
RUN chmod 755 /usr/local/bin/ha-entrypoint.sh

ENTRYPOINT ["/bin/bash", "/usr/local/bin/ha-entrypoint.sh"]
