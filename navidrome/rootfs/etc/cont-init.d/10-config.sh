#!/usr/bin/env bashio
# shellcheck shell=bash
# Reads /data/options.json, exports all ND_* as ENV and writes
# /run/navidrome.env as a persistent copy for navidrome-run.sh.
# IMPORTANT: no 'readonly' for variables that other scripts use too —
# this script is loaded via 'source', so readonly stays in the shell!
set -e

JSONSOURCE="/data/options.json"
ENVFILE="/run/navidrome.env"

# --- Scan schedule check ---
# Navidrome aborts at start (FATAL, the app then shows "error") when
# ND_SCANNER_SCHEDULE cannot be parsed. Accepted by Navidrome (checked against
# Navidrome 0.64.2): "0" or empty (no periodic scan), the descriptors @yearly,
# @annually, @monthly, @weekly, @daily, @midnight, @hourly, "@every <duration>"
# (for example "@every 24h", "@every 1h30m") and cron expressions with 5 or 6
# fields. This check is deliberately coarse (it does not test the value ranges
# of a cron field); it only catches the typical mistakes.
_nd_schedule_valid() {
  local value="$1"
  local -a fields
  case "${value}" in
    "" | "0") return 0 ;;
    "@yearly" | "@annually" | "@monthly" | "@weekly" | "@daily" | "@midnight" | "@hourly") return 0 ;;
    "@every "*)
      [[ "${value#@every }" =~ ^([0-9]+(\.[0-9]+)?(ns|us|ms|s|m|h))+$ ]] && return 0
      return 1
      ;;
    "@"*) return 1 ;;
  esac
  read -r -a fields <<< "${value}"
  if [ "${#fields[@]}" -ne 5 ] && [ "${#fields[@]}" -ne 6 ]; then
    return 1
  fi
  local field
  for field in "${fields[@]}"; do
    [[ "${field}" =~ ^[0-9A-Za-z*/,?-]+$ ]] || return 1
  done
  return 0
}

# --- Log level (applies to the app logs and to Navidrome) ---
LOG_LEVEL="$(bashio::config 'log_level')"
bashio::log.level "${LOG_LEVEL}"

bashio::log.info "Loading Navidrome configuration..."

# --- Required fields ---
ND_MUSICFOLDER="$(bashio::config 'ND_MUSICFOLDER')"
ND_DATAFOLDER="$(bashio::config 'ND_DATAFOLDER')"

if bashio::var.is_empty "${ND_MUSICFOLDER}"; then
  bashio::log.fatal "ND_MUSICFOLDER is not set — please configure the music folder!"
  exit 1
fi

# --- Control characters in the data folder ---
# The backup collision check below reads one line only; a newline or another control
# character in the path would hide the rest of it. A newline at the END would even be
# dropped by "$(bashio::config ...)" before the check, so the raw value in options.json is
# checked as well. Refuse such a value; nothing is changed.
# shellcheck source=/dev/null
. /usr/lib/navidrome/backup_exclude.sh
if nd_has_control_chars "${ND_DATAFOLDER}" || nd_option_has_control_chars "${JSONSOURCE}" ND_DATAFOLDER; then
  bashio::log.fatal "ND_DATAFOLDER contains a newline (also at the end) or another control character and cannot be used. Nothing was changed. Set ND_DATAFOLDER to a plain path such as /data (the default)."
  exit 1
fi

# --- Backup collision guard ---
# config.yaml (backup_exclude) leaves the regenerable cache folders out of Home Assistant
# backups. The Supervisor matches those patterns against the END of every path, so a data
# folder that ends like one of them would be left out as a whole, database included, and
# a restore would come back without it. Refuse to start instead; nothing is changed or
# deleted. The pattern list lives in backup_exclude.sh (kept equal to config.yaml by
# navidrome/tests/test_backup_exclude.py). Sourced above.
if nd_datafolder_excluded "${ND_DATAFOLDER}"; then
  bashio::log.fatal "ND_DATAFOLDER=${ND_DATAFOLDER} cannot be used: ${ND_EXCLUDED_BY_PATH} matches the backup exclude pattern '${ND_EXCLUDED_BY_PATTERN}' (config.yaml, backup_exclude). Home Assistant backups would leave out this folder with the database and a restore would lose it. Nothing was changed. Set ND_DATAFOLDER to /data (the default) or to another folder below /data whose path does not end like that, for example /data/music-db."
  exit 1
fi

# --- Migration: old, NON-persistent data path (bug up to v2.1.2) ---
# Up to v2.1.2 the default pointed to /config/addons_config/navidrome without
# "addon_config" being in the map block -> the path lived in the ephemeral
# container layer and was emptied on every restart/recreate (DB + admin user gone).
LEGACY_DATAFOLDER="/config/addons_config/navidrome"
if [ "${ND_DATAFOLDER}" != "${LEGACY_DATAFOLDER}" ] && [ -f "${LEGACY_DATAFOLDER}/navidrome.db" ] && [ ! -f "${ND_DATAFOLDER}/navidrome.db" ]; then
  bashio::log.warning "Migrating old data from ${LEGACY_DATAFOLDER} to ${ND_DATAFOLDER} (data folder bugfix)..."
  mkdir -p "${ND_DATAFOLDER}"
  cp -a "${LEGACY_DATAFOLDER}/." "${ND_DATAFOLDER}/"
  bashio::log.warning "Migration finished. Please check that your admin user is back."
fi

# --- Persistence guard ---
# Only /data is guaranteed to be persistent without a map entry. Every other
# path needs the matching map entry in config.yaml, otherwise the DB is lost
# again on the next container recreate.
case "${ND_DATAFOLDER}" in
  /data|/data/*) : ;;
  /config/addons_config/*)
    bashio::log.warning "ND_DATAFOLDER=${ND_DATAFOLDER} -- make sure 'app_config' is in the map block of config.yaml, otherwise this path is NOT persistent!"
    ;;
  *)
    bashio::log.warning "ND_DATAFOLDER=${ND_DATAFOLDER} is neither /data nor /config/addons_config/* -- this path is most likely NOT persistent and the database will be lost on the next restart!"
    ;;
esac

# --- Cache folder ---
# The cache is always /data/cache, independent of ND_DATAFOLDER. That keeps it on
# the persistent volume and lets config.yaml (backup_exclude) name the regenerable
# cache folders, which the Supervisor cannot do for a movable folder.
ND_CACHEFOLDER="/data/cache"
# compare the normalized path ("/data/" and "/data//cache" must behave like "/data" and "/data/cache")
nd_normalize_path "${ND_DATAFOLDER}"
ND_DATAFOLDER_NORM="${ND_NORMALIZED_PATH}"
case "${ND_DATAFOLDER_NORM}" in
  "${ND_CACHEFOLDER}"|"${ND_CACHEFOLDER}"/*)
    bashio::log.warning "ND_DATAFOLDER=${ND_DATAFOLDER} lies in the cache folder ${ND_CACHEFOLDER}: the database sits next to (or inside) the caches. Use /data instead and move navidrome.db, navidrome.db-wal and navidrome.db-shm there."
    ;;
esac
# An old cache below a custom data folder is no longer used (it stays on disk)
if [ "${ND_DATAFOLDER_NORM}/cache" != "${ND_CACHEFOLDER}" ] && [ -d "${ND_DATAFOLDER}/cache" ]; then
  bashio::log.info "The old cache folders ${ND_DATAFOLDER}/cache/images and ${ND_DATAFOLDER}/cache/transcoding are no longer used (cache is now ${ND_CACHEFOLDER}); you can delete these two folders. Do not delete anything else in ${ND_DATAFOLDER}/cache, for example plugins."
fi

# --- Create folders ---
mkdir -p "${ND_DATAFOLDER}"

if [ ! -d "${ND_MUSICFOLDER}" ]; then
  bashio::log.warning "Music folder '${ND_MUSICFOLDER}' does not exist yet."
else
  bashio::log.info "Music folder: ${ND_MUSICFOLDER}"
fi
bashio::log.info "Data folder : ${ND_DATAFOLDER}"
bashio::log.info "Cache folder: ${ND_CACHEFOLDER}"

# --- Multiple music folders via Symlinks ---
if bashio::config.has_value 'ND_EXTRA_MUSIC_FOLDERS'; then
  EXTRA="$(bashio::config 'ND_EXTRA_MUSIC_FOLDERS')"
  IFS=',' read -ra EXTRA_DIRS <<< "${EXTRA}"
  for DIR in "${EXTRA_DIRS[@]}"; do
    # Trim surrounding whitespace, not spaces inside a valid path.
    DIR="${DIR#"${DIR%%[![:space:]]*}"}"
    DIR="${DIR%"${DIR##*[![:space:]]}"}"
    [ -z "${DIR}" ] && continue
    LINKNAME="${ND_MUSICFOLDER}/$(basename "${DIR}")"
    if [ -d "${DIR}" ]; then
      # Never overwrite an existing file or create nested links in a directory.
      if [ -e "${LINKNAME}" ] || [ -L "${LINKNAME}" ]; then
        bashio::log.info "Extra music folder path already exists (left unchanged): ${LINKNAME}"
      elif ln -sT -- "${DIR}" "${LINKNAME}"; then
        bashio::log.info "Extra music folder: ${DIR} -> ${LINKNAME}"
      else
        bashio::log.warning "Could not link extra music folder: ${DIR}"
      fi
    else
      bashio::log.warning "Extra music folder not found: ${DIR} (skipped)"
    fi
  done
fi

# --- Initialize the ENV file ---
mkdir -p /run
# Create privately before writing; never truncate a pre-existing symlink.
ENV_TMP="$(mktemp /run/navidrome.env.XXXXXX)"
trap 'rm -f -- "${ENV_TMP}"' EXIT
chmod 600 "${ENV_TMP}"

_env_write() {
  local KEY="$1"
  local VALUE="$2"
  export "${KEY}=${VALUE}"
  printf '%s=%s\n' "${KEY}" "$(printf '%q' "${VALUE}")" >> "${ENV_TMP}"
}

# Always set the required fields
_env_write ND_MUSICFOLDER "${ND_MUSICFOLDER}"
_env_write ND_DATAFOLDER  "${ND_DATAFOLDER}"
_env_write ND_CACHEFOLDER "${ND_CACHEFOLDER}"
_env_write ND_ADDRESS     "0.0.0.0"
_env_write ND_PORT        "4533"
# Navidrome uses "warn" instead of "warning"
case "${LOG_LEVEL}" in
  warning) _env_write ND_LOGLEVEL "warn" ;;
  *)       _env_write ND_LOGLEVEL "${LOG_LEVEL}" ;;
esac

# --- Export all ND_* from options.json ---
bashio::log.info "Exporting Navidrome variables:"

mapfile -t ALL_KEYS < <(jq -r 'keys[]' "${JSONSOURCE}")

for KEY in "${ALL_KEYS[@]}"; do
  [[ "${KEY}" =~ ^ND_[A-Z0-9_]+$ ]] || continue
  [[ "${KEY}" == "ND_MUSICFOLDER" ]]           && continue
  [[ "${KEY}" == "ND_DATAFOLDER" ]]            && continue
  [[ "${KEY}" == "ND_EXTRA_MUSIC_FOLDERS" ]]   && continue
  [[ "${KEY}" == "ND_LOGLEVEL" ]]              && continue  # comes from log_level
  # Wrapper-owned settings must not be overwritten by stray raw JSON keys.
  case "${KEY}" in ND_CACHEFOLDER|ND_ADDRESS|ND_PORT) continue ;; esac

  # jq: boolean false → "false", null → "", empty → ""
  VALUE="$(jq -r --arg k "${KEY}" '
    .[$k] |
    if . == null then "" 
    elif type == "boolean" then tostring
    elif type == "number" then tostring
    else .
    end
  ' "${JSONSOURCE}")"

  # Skip empty strings (optional fields that are not set)
  [ -z "${VALUE}" ] && continue

  # An unparsable schedule would make Navidrome stop at start. Warn and use the
  # default instead, so the app keeps running and the cause is visible in the log.
  if [[ "${KEY}" == "ND_SCANNER_SCHEDULE" ]] && ! _nd_schedule_valid "${VALUE}"; then
    bashio::log.warning "ND_SCANNER_SCHEDULE is invalid: '${VALUE}'. Using '@every 24h' instead. Examples: '@every 24h', '@daily', '0 3 * * *' (every day at 03:00), '0' (no periodic scan)."
    VALUE="@every 24h"
  fi

  _env_write "${KEY}" "${VALUE}"

  if [[ "${KEY}" == *SECRET* ]] || [[ "${KEY}" == *APIKEY* ]] || [[ "${KEY}" == *PASSWORD* ]]; then
    bashio::log.blue "  ${KEY}=******"
  else
    bashio::log.blue "  ${KEY}=${VALUE}"
  fi
done

mv -fT -- "${ENV_TMP}" "${ENVFILE}"
trap - EXIT
bashio::log.info "ENV file written: ${ENVFILE}"
bashio::log.info "Navidrome listens on 0.0.0.0:4533"
