# shellcheck shell=bash
# Sourced by /etc/cont-init.d/10-config.sh (no bashio needed, so the tests can source it too).
#
# NAVIDROME_BACKUP_EXCLUDE must stay identical to `backup_exclude:` in config.yaml
# (same patterns, same order); navidrome/tests/test_backup_exclude.py checks that.
#
# How the Supervisor applies them (Supervisor 2026.12.2, apps/app.py, tested in ha-testenv):
# every file and folder of /data is matched with Path.match(pattern) against its full
# path. A relative pattern is compared with the LAST segments of the path, so it is not
# anchored at /data: it hits wherever a path ends like that. A matching folder is left
# out of the backup together with everything below it.
# That would also drop the database if the data folder itself, or one of its parents,
# ends like a pattern. 10-config.sh refuses to start then (nd_datafolder_excluded).
NAVIDROME_BACKUP_EXCLUDE=(
  "cache/images/??/??"
  "cache/transcoding/??/??"
)

# nd_has_control_chars <string>: exit 0 if the string contains a newline or any other control
# character. The path checks below read one line only, so such a data folder is refused
# outright (10-config.sh) instead of being checked on its first line.
nd_has_control_chars() {
  [[ "$1" =~ [[:cntrl:]] ]]
}

# nd_option_has_control_chars <options.json> <key>: exit 0 if the raw JSON value of the option
# contains a control character (also a newline at the END, which "$(...)" would strip before
# the checks above ever see it). jq reads the file directly, no command substitution. Exit 1 if
# the file or the key is missing or the value is clean.
nd_option_has_control_chars() {
  jq -e --arg k "$2" '(.[$k] // "") | tostring | test("[[:cntrl:]]")' "$1" > /dev/null 2>&1
}

# nd_normalize_path <path>: collapse "//", drop "." and trailing "/", resolve ".." (no symlinks).
# Result in ND_NORMALIZED_PATH (not via $(...), the segments of the caller stay untouched).
nd_normalize_path() {
  local part
  local -a in out=()
  IFS=/ read -r -a in <<< "$1"
  for part in "${in[@]}"; do
    case "${part}" in
      "" | ".") ;;
      "..")
        if [ "${#out[@]}" -gt 0 ]; then
          unset 'out[${#out[@]}-1]'
        fi
        ;;
      *) out+=("${part}") ;;
    esac
  done
  ND_NORMALIZED_PATH="/$(IFS=/; echo "${out[*]}")"
}

# nd_glob_to_regex <glob segment>: "?" = one character, "*" = any characters, everything else
# literal. Result in ND_GLOB_REGEX (anchored), used with =~ (no unquoted glob matching needed).
nd_glob_to_regex() {
  local glob="$1" c i
  ND_GLOB_REGEX="^"
  for ((i = 0; i < ${#glob}; i++)); do
    c="${glob:i:1}"
    case "${c}" in
      "?") ND_GLOB_REGEX+="." ;;
      "*") ND_GLOB_REGEX+=".*" ;;
      [A-Za-z0-9_]) ND_GLOB_REGEX+="${c}" ;;
      *) ND_GLOB_REGEX+="\\${c}" ;;
    esac
  done
  ND_GLOB_REGEX+="$"
}

# nd_datafolder_excluded <absolute path>: exit 0 if the path, or one of its parents below /data,
# ends like a NAVIDROME_BACKUP_EXCLUDE pattern, so that the files in it would be left out of a
# backup. Only paths below /data are checked (nothing else is backed up as app data).
# Sets ND_EXCLUDED_BY_PATH and ND_EXCLUDED_BY_PATTERN for the message (read by 10-config.sh).
# "?" must match exactly one character as in Python (a Unicode character, not a byte), whatever
# locale the caller has: the regex matching below therefore runs under a UTF-8 locale (local to
# this function). If that locale cannot be set, a path with non-ASCII characters is refused
# (fail closed) instead of being compared byte by byte.
nd_datafolder_excluded() {
  local pattern i j n m ok
  local LC_ALL=C.UTF-8
  local -a segs pat
  nd_normalize_path "$1"
  case "${ND_NORMALIZED_PATH}" in
    /data | /data/*) ;;
    *) return 1 ;;
  esac
  if ! [[ $'\xc3\xa4' =~ ^.$ ]] && [[ "${ND_NORMALIZED_PATH}" =~ [^\ -~] ]]; then
    ND_EXCLUDED_BY_PATH="${ND_NORMALIZED_PATH}"
    ND_EXCLUDED_BY_PATTERN="(UTF-8 locale unavailable, non-ASCII path)"
    export ND_EXCLUDED_BY_PATH ND_EXCLUDED_BY_PATTERN
    return 0
  fi
  IFS=/ read -r -a segs <<< "${ND_NORMALIZED_PATH#/}"
  n="${#segs[@]}"
  for pattern in "${NAVIDROME_BACKUP_EXCLUDE[@]}"; do
    IFS=/ read -r -a pat <<< "${pattern}"
    m="${#pat[@]}"
    # prefix of i segments (i=1 is /data itself); the pattern needs m segments below /data
    for ((i = m + 1; i <= n; i++)); do
      ok=1
      for ((j = 0; j < m; j++)); do
        nd_glob_to_regex "${pat[j]}"
        [[ "${segs[i - m + j]}" =~ ${ND_GLOB_REGEX} ]] || { ok=0; break; }
      done
      if [ "${ok}" -eq 1 ]; then
        # exported (not only set) because 10-config.sh reads them after the call
        ND_EXCLUDED_BY_PATH="/$(IFS=/; echo "${segs[*]:0:i}")"
        ND_EXCLUDED_BY_PATTERN="${pattern}"
        export ND_EXCLUDED_BY_PATH ND_EXCLUDED_BY_PATTERN
        return 0
      fi
    done
  done
  return 1
}
