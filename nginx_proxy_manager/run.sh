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
# with a short-lived self-signed dummy so nginx starts - the host with the
# broken certificate then only shows a browser warning instead of crippling
# the whole reverse proxy. Once a real certificate is issued successfully,
# Certbot overwrites the dummy automatically.
#
# An existing private key is never overwritten:
#  - key present and usable, certificate missing: the dummy is signed with the
#    existing key, the key file is not touched;
#  - key missing or unusable: a new pair is written to temporary files and moved
#    into place; whatever non-empty file was there before is moved to
#    /data/npm/selfheal-backup/<timestamp>/ first (outside of the Certbot tree).
#
# Certbot may write a real certificate while the dummy is being generated. So the
# files are only replaced while holding Certbot's own lock (an fcntl lock on
# .certbot.lock in its config directory, taken without waiting). Under that lock
# the check "is the pair complete?" is made again, and key and certificate must
# still look exactly as they did before the dummy was generated. Otherwise
# nothing is replaced and the next round looks again. A link into Certbot's
# archive/ folder is set aside by copying its content (the target stays).
SELFHEAL_BACKUP=/data/npm/selfheal-backup
CERTBOT_LOCK=/data/npm/letsencrypt/.certbot.lock

selfheal_backup() {
    # $1 = file to set aside (a dangling link counts as present)
    if [ -e "$1" ] || [ -L "$1" ]; then
        if [ -s "$1" ]; then
            BK_DIR="${SELFHEAL_BACKUP}/${BACKUP_STAMP}$(dirname "$1")"
            if [ -L "$1" ]; then
                # Certbot keeps live/<name>/*.pem as relative links into archive/.
                # Moving such a link would leave a dangling link in the backup tree,
                # so the content is copied and only the link is removed; the
                # archive/ target is not touched. The copy keeps the file mode (no ownership change).
                (umask 077 && mkdir -p "${BK_DIR}") && cp -L --preserve=mode -- "$1" "${BK_DIR}/" \
                    && rm -f -- "$1" \
                    && log "Copied content aside and removed the link: $1 -> ${BK_DIR}/"
            else
                (umask 077 && mkdir -p "${BK_DIR}") && mv "$1" "${BK_DIR}/" \
                    && log "Moved aside: $1 -> ${BK_DIR}/"
            fi
        else
            rm -f "$1"
        fi
    fi
}

cert_sig() {
    # state of each file (link itself, target, link text) to notice any change
    for F in "$@"; do
        stat -c '%i %s %Y' -- "${F}" 2>/dev/null || echo missing
        stat -L -c '%i %s %Y' -- "${F}" 2>/dev/null || echo missing
        readlink -- "${F}" 2>/dev/null || true
    done
}

selfheal_cert() {
    CERT_PATH="$1"
    CERT_DIR="$(dirname "${CERT_PATH}")"
    KEY_PATH="${CERT_DIR}/privkey.pem"
    if [ -s "${CERT_PATH}" ] && [ -s "${KEY_PATH}" ]; then
        return 0
    fi
    mkdir -p "${CERT_DIR}"
    BACKUP_STAMP="$(date +%Y%m%dT%H%M%S)"
    SIG_BEFORE="$(cert_sig "${KEY_PATH}" "${CERT_PATH}")"
    if [ -s "${KEY_PATH}" ] && openssl pkey -in "${KEY_PATH}" -noout >/dev/null 2>&1; then
        # only the certificate is missing: reuse the existing key, never rewrite it
        MODE=cert
        openssl req -x509 -new -key "${KEY_PATH}" -out "${CERT_PATH}.tmp" \
            -days 1 -subj "/CN=localhost" >/dev/null 2>&1 || MODE=failed
    else
        MODE=pair
        openssl req -x509 -nodes -newkey rsa:2048 \
            -keyout "${KEY_PATH}.tmp" -out "${CERT_PATH}.tmp" \
            -days 1 -subj "/CN=localhost" >/dev/null 2>&1 || MODE=failed
    fi
    if [ "${MODE}" != "failed" ]; then
        {
            if ! flock --fcntl -n 9; then
                log "Certbot is running, self-heal of ${CERT_PATH} postponed"
            elif [ -s "${KEY_PATH}" ] && [ -s "${CERT_PATH}" ]; then
                log "Certificate and key are complete now, nothing replaced: ${CERT_PATH}"
            elif [ "$(cert_sig "${KEY_PATH}" "${CERT_PATH}")" != "${SIG_BEFORE}" ]; then
                log "Certificate files changed meanwhile, nothing replaced: ${CERT_PATH}"
            elif [ "${MODE}" = "cert" ]; then
                selfheal_backup "${CERT_PATH}"
                mv -n "${CERT_PATH}.tmp" "${CERT_PATH}" \
                    && log "Self-healed missing certificate: ${CERT_PATH} (dummy signed with the existing key)"
            else
                selfheal_backup "${KEY_PATH}"
                selfheal_backup "${CERT_PATH}"
                mv -n "${KEY_PATH}.tmp" "${KEY_PATH}" && mv -n "${CERT_PATH}.tmp" "${CERT_PATH}" \
                    && log "Self-healed missing certificate: ${CERT_PATH} (dummy with a new key, will be replaced by a real one once issuance succeeds)"
            fi
        } 9>>"${CERTBOT_LOCK}"
    fi
    rm -f "${KEY_PATH}.tmp" "${CERT_PATH}.tmp"
}

(
    for _ in $(seq 1 40); do
        grep -rhoE 'ssl_certificate[[:space:]]+/etc/letsencrypt/live/[^;[:space:]]+' \
            /data/nginx /etc/nginx/conf.d 2>/dev/null \
            | awk '{print $2}' \
            | while read -r CERT_PATH; do
                selfheal_cert "${CERT_PATH}"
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
# upstream level 'warn' (no more writes than upstream). Only the error_log lines
# that NPM itself generates are touched: the fixed log names under /data/logs in
# the image configs and the one line per generated host config. In the host
# templates that line always comes before the host's advanced configuration, so
# only the FIRST error_log line with an NPM log name is changed in such a file;
# a line with the same name that the user adds later (advanced configuration)
# keeps whatever the user wrote. Stream configs have no advanced configuration
# and carry one generated line per protocol, so there every line is changed.
# Custom snippets under /data/nginx/custom are never touched. Only files whose
# generated line still carries the other level are rewritten, so a normal start
# writes nothing here.
NGINX_ERR="warn"
OTHER_ERR="error"
if [ "${LOG_LEVEL}" = "error" ]; then
    NGINX_ERR="error"
    OTHER_ERR="warn"
fi
# host id: a number in the generated configs, '{{ id }}' in the templates
LOG_ID='([0-9]+|\{\{[[:space:]]*id[[:space:]]*\}\})'
LOG_HEAD='^([[:space:]]*error_log[[:space:]]+/data/logs/'
LOG_TAIL='_error\.log)[[:space:]]+'
LOG_ONE="${LOG_HEAD}(fallback|fallback_http|letsencrypt-requests|default-host|(proxy|dead|redirection)-host-${LOG_ID})${LOG_TAIL}"
LOG_ALL="${LOG_HEAD}stream-${LOG_ID}${LOG_TAIL}"
shopt -s nullglob
LOG_CONFS=(
    /etc/nginx/nginx.conf /etc/nginx/conf.d/*.conf /app/templates/*.conf
    /data/nginx/{default_host,proxy_host,redirection_host,dead_host,stream,temp}/*.conf
)
shopt -u nullglob
for CONF in "${LOG_CONFS[@]}"; do
    # first generated line: does it still carry the other level? (q1 = yes)
    if ! sed -n -E "0,\\#${LOG_ONE}(warn|error);#{\\#${LOG_ONE}${OTHER_ERR};#q1}" "${CONF}" 2>/dev/null; then
        sed -i -E "0,\\#${LOG_ONE}(warn|error);# s#${LOG_ONE}${OTHER_ERR};#\\1 ${NGINX_ERR};#" "${CONF}" \
            || log "WARNING: could not set the nginx error log level in ${CONF}"
    fi
    if grep -qE "${LOG_ALL}${OTHER_ERR};" "${CONF}" 2>/dev/null; then
        sed -i -E "s#${LOG_ALL}${OTHER_ERR};#\\1 ${NGINX_ERR};#" "${CONF}" \
            || log "WARNING: could not set the nginx error log level in ${CONF}"
    fi
done

log "ENV set – handing over to NPM /init..."
exec /init
