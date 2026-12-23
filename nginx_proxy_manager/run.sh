#!/bin/bash
# ==============================================================================
# Nginx Proxy Manager – HA Wrapper Entrypoint
# ==============================================================================
set -e

log() { echo "[npm-ha] $*"; }

# The Supervisor writes the options to /data/options.json before every start.
# Reading the file (instead of the API) cannot silently fall back to defaults.
OPTIONS=/data/options.json
cfg() {
    jq -r ".${1} // empty" "${OPTIONS}"
}

log "Reading Home Assistant configuration..."
if ! jq -e . "${OPTIONS}" >/dev/null 2>&1; then
    log "ERROR: ${OPTIONS} is missing or not valid JSON"
    exit 1
fi

# ── Data Paths ────────────────────────────────────────────────────────────────
mkdir -p /data/npm/data /data/npm/letsencrypt

# ── Persistent certificates ────────────────────────────────────────────────────
# Certbot writes straight into /data, so a certificate survives a stop or crash
# right after it was issued.
if [ ! -L /etc/letsencrypt ]; then
    rm -rf /etc/letsencrypt
    ln -s /data/npm/letsencrypt /etc/letsencrypt
fi

# ── Self-healing: missing certificates (dummy instead of crash loop) ──────────────
# If a Certbot request fails (e.g. a DuckDNS DNS-01 error), NPM still
# generates an nginx config pointing at the (never created) certificate.
# nginx then crashes in an endless loop and takes ALL proxy hosts down with
# it, not just the faulty one. This watcher patches missing certificate files
# with a short-lived self-signed dummy so nginx starts — the host with the
# broken certificate then only shows a browser warning instead of crippling
# the whole reverse proxy. Once a real certificate is issued successfully,
# Certbot overwrites the dummy automatically.
(
    for _ in $(seq 1 40); do
        grep -rhoE 'ssl_certificate[[:space:]]+/etc/letsencrypt/live/[^;[:space:]]+' \
            /data/nginx /etc/nginx/conf.d 2>/dev/null \
            | awk '{print $2}' \
            | while read -r CERT_PATH; do
                CERT_DIR="$(dirname "${CERT_PATH}")"
                KEY_PATH="${CERT_DIR}/privkey.pem"
                if [ ! -s "${CERT_PATH}" ] || [ ! -s "${KEY_PATH}" ]; then
                    mkdir -p "${CERT_DIR}"
                    openssl req -x509 -nodes -newkey rsa:2048 \
                        -keyout "${KEY_PATH}" -out "${CERT_PATH}" \
                        -days 1 -subj "/CN=localhost" 2>/dev/null \
                        && log "Self-healed missing certificate: ${CERT_PATH} (dummy, will be replaced by a real one once issuance succeeds)"
                fi
            done || true
        sleep 3
    done
) &

# ── Database ─────────────────────────────────────────────────────────────────
DB_TYPE="$(cfg 'db_type')"

if [ "${DB_TYPE}" = "mariadb" ]; then
    DB_MYSQL_HOST="$(cfg 'mariadb_host')"
    DB_MYSQL_PORT="$(cfg 'mariadb_port')"
    DB_MYSQL_NAME="$(cfg 'mariadb_name')"
    DB_MYSQL_USER="$(cfg 'mariadb_user')"
    DB_MYSQL_PASSWORD="$(cfg 'mariadb_password')"
    export DB_MYSQL_HOST DB_MYSQL_PORT DB_MYSQL_NAME DB_MYSQL_USER DB_MYSQL_PASSWORD
    if [ -z "${DB_MYSQL_HOST}" ]; then
        log "ERROR: db_type is mariadb but mariadb_host is empty"
        exit 1
    fi
    if [ -z "${DB_MYSQL_PASSWORD}" ]; then
        log "WARNING: mariadb_password is empty - the database connection will most likely fail."
    fi
    log "MariaDB: ${DB_MYSQL_HOST}:${DB_MYSQL_PORT}/${DB_MYSQL_NAME}"
else
    export DB_SQLITE_FILE="/data/npm/data/database.sqlite"
    log "SQLite: ${DB_SQLITE_FILE}"
fi

# ── IPv6 ──────────────────────────────────────────────────────────────────────
if [ "$(cfg 'disable_ipv6')" = "true" ]; then
    export DISABLE_IPV6="true"
fi

# ── Misc ──────────────────────────────────────────────────────────────────────
export NODE_ENV="production"
LOG_LEVEL="$(cfg 'log_level')"
# The Node backend knows no log levels, only a debug switch
if [ "${LOG_LEVEL}" = "debug" ]; then
    export DEBUG="true"
fi

# nginx error logs: 'error' drops warnings, every other value keeps the
# upstream level 'warn' (no more writes than upstream). Only files that still
# carry the other level are rewritten, so a normal start writes nothing here.
NGINX_ERR="warn"
OTHER_ERR="error"
if [ "${LOG_LEVEL}" = "error" ]; then
    NGINX_ERR="error"
    OTHER_ERR="warn"
fi
grep -lE "_error\.log[[:space:]]+${OTHER_ERR};" \
    /etc/nginx/nginx.conf /etc/nginx/conf.d/*.conf /app/templates/*.conf \
    /data/nginx/*/*.conf 2>/dev/null \
    | while read -r CONF; do
        sed -i -E "s/(_error\.log)[[:space:]]+${OTHER_ERR};/\1 ${NGINX_ERR};/" "${CONF}"
    done || true

log "ENV set – handing over to NPM /init..."
exec /init
