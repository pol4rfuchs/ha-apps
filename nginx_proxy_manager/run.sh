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
#  - key missing or unusable: a new pair is written to temporary files. A
#    non-empty file that is replaced is first copied to
#    /data/npm/selfheal-backup/<timestamp>/ (outside of the Certbot tree). If a
#    copy fails, nothing is replaced. If any later step fails (removing, installing,
#    key and certificate do not match) the original files are put back and this
#    attempt's copies are removed again, so a failing repair leaves neither
#    changed files nor growing copies. Only a repair that succeeded keeps its copies.
#    Success is only reported once the installed key and certificate match.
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
    # $1 = file to set aside. Only a COPY is made here; the original is removed
    # later, and only after every copy succeeded. A file that is empty or a
    # dangling link holds nothing worth keeping (returns 0). Certbot keeps
    # live/<name>/*.pem as relative links into archive/, so the content is copied
    # (cp -L) and the archive/ target stays untouched. The copy keeps the file
    # mode, not the ownership.
    [ -e "$1" ] || [ -L "$1" ] || return 0
    [ -s "$1" ] || return 0
    BK_DIR="${SELFHEAL_BACKUP}/${BACKUP_STAMP}$(dirname "$1")"
    (umask 077 && mkdir -p "${BK_DIR}") && cp -L --preserve=mode -- "$1" "${BK_DIR}/" \
        && log "Copied aside: $1 -> ${BK_DIR}/"
}

pubkey_of_key() { openssl pkey -in "$1" -pubout 2>/dev/null; }
pubkey_of_cert() { openssl x509 -in "$1" -noout -pubkey 2>/dev/null; }

selfheal_drop_copies() {
    # Removes the copies THIS attempt made (only those files, a folder of the same
    # second may hold another certificate's copies) and any folder left empty, so
    # a failed attempt leaves nothing behind. Used when the originals are in place.
    for F in "${TARGETS[@]}"; do
        rm -f -- "${SELFHEAL_BACKUP}/${BACKUP_STAMP}${F}" 2>/dev/null || true
    done
    find "${SELFHEAL_BACKUP}/${BACKUP_STAMP}" -depth -type d -empty -delete 2>/dev/null || true
    rmdir "${SELFHEAL_BACKUP}" 2>/dev/null || true
}

selfheal_putback() {
    # Puts every target back exactly as it was before the repair: a link as the
    # same link, a file from its copy, an empty file as empty file, a missing
    # file stays missing. ORIG was filled by selfheal_replace.
    for F in "${TARGETS[@]}"; do
        rm -f -- "${F}" || return 1
        case "${ORIG[${F}]-}" in
            link:*) ln -s -- "${ORIG[${F}]#link:}" "${F}" || return 1 ;;
            file)
                if [ -s "${SELFHEAL_BACKUP}/${BACKUP_STAMP}${F}" ]; then
                    cp --preserve=mode,timestamps -- "${SELFHEAL_BACKUP}/${BACKUP_STAMP}${F}" "${F}" || return 1
                else
                    : > "${F}" || return 1
                fi
                ;;
            *) ;;
        esac
    done
}

selfheal_abort() {
    # $1 = reason. Failure after the originals were removed: put them back, then
    # drop this attempt's copies (the original is in place, a copy of it adds
    # nothing and would pile up with every retry). If the put-back itself fails,
    # the copies stay: they are then the only record.
    log "ERROR: $1"
    if [ "${REMOVED}" = 1 ] && ! selfheal_putback; then
        log "ERROR: could not put the original files back, copies are in ${SELFHEAL_BACKUP}/${BACKUP_STAMP}"
        return 1
    fi
    selfheal_drop_copies
    return 1
}

selfheal_replace() {
    # Replaces the missing/unusable files with the new ones (*.tmp). Every step is
    # checked on its own (this runs where set -e does not apply). On any failure
    # the state from before the attempt is restored and the attempt's copies are
    # removed (selfheal_abort); the *.tmp files are removed by the caller and the
    # next round looks again. Success is only reported once the installed key and
    # certificate belong together (and, for a new pair, are the new ones).
    local -A ORIG=()
    REMOVED=0
    if [ "${MODE}" = "pair" ]; then
        PUB_WANT="$(pubkey_of_key "${KEY_PATH}.tmp")"
        TARGETS=("${KEY_PATH}" "${CERT_PATH}")
    else
        TARGETS=("${CERT_PATH}")
    fi
    if [ -z "$(pubkey_of_cert "${CERT_PATH}.tmp")" ] || { [ "${MODE}" = "pair" ] && [ -z "${PUB_WANT}" ]; }; then
        log "ERROR: the generated certificate files are not usable, nothing replaced: ${CERT_PATH}"
        return 1
    fi
    for F in "${TARGETS[@]}"; do
        if [ -L "${F}" ]; then
            ORIG[${F}]="link:$(readlink -- "${F}")"
        elif [ -e "${F}" ]; then
            ORIG[${F}]="file"
        fi
    done
    for F in "${TARGETS[@]}"; do
        selfheal_backup "${F}" || { selfheal_abort "could not set ${F} aside (disk full or not writable?), nothing replaced"; return 1; }
    done
    REMOVED=1
    for F in "${TARGETS[@]}"; do
        if ! rm -f -- "${F}" || [ -e "${F}" ] || [ -L "${F}" ]; then
            selfheal_abort "could not remove ${F}, original files put back"
            return 1
        fi
    done
    if [ "${MODE}" = "pair" ]; then
        mv -n -- "${KEY_PATH}.tmp" "${KEY_PATH}" || { selfheal_abort "could not install ${KEY_PATH}, original files put back"; return 1; }
    fi
    mv -n -- "${CERT_PATH}.tmp" "${CERT_PATH}" || { selfheal_abort "could not install ${CERT_PATH}, original files put back"; return 1; }
    # mv -n may report success although it skipped a file (older coreutils), so
    # compare the installed files with what was meant to be installed
    PUB_KEY="$(pubkey_of_key "${KEY_PATH}")"
    PUB_CERT="$(pubkey_of_cert "${CERT_PATH}")"
    if [ -z "${PUB_KEY}" ] || [ "${PUB_KEY}" != "${PUB_CERT}" ] \
        || { [ "${MODE}" = "pair" ] && [ "${PUB_KEY}" != "${PUB_WANT}" ]; }; then
        selfheal_abort "key and certificate do not match after the repair, original files put back: ${CERT_PATH}"
        return 1
    fi
    if [ "${MODE}" = "pair" ]; then
        log "Self-healed missing certificate: ${CERT_PATH} (dummy with a new key, will be replaced by a real one once issuance succeeds)"
    else
        log "Self-healed missing certificate: ${CERT_PATH} (dummy signed with the existing key)"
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
            else
                selfheal_replace || true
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
