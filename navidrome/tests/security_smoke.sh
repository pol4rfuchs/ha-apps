#!/usr/bin/env bash
# Native CI only; never publish an image or mount real HA/user data.
set -euo pipefail

image="$1"
work="$(mktemp -d)"
name="navidrome-security"
base="http://127.0.0.1:4533"
mock_pid=""
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  if [[ -n "$mock_pid" ]]; then kill "$mock_pid" 2>/dev/null || true; fi
  sudo apparmor_parser -R navidrome/apparmor.txt || true
  sudo rm -rf -- "$work"
}
trap cleanup EXIT
trap 'docker logs "$name" 2>&1 | tail -n 100 || true' ERR

mkdir -p "$work"/{data,config,homeassistant/.storage,media/music,share/"Music With Space"}
printf 'synthetic secret\n' > "$work/homeassistant/secrets.yaml"
printf 'synthetic auth\n' > "$work/homeassistant/.storage/auth"
/usr/bin/python3 - "$work/data/options.json" <<'PY'
import json
import sys
import yaml
with open("navidrome/config.yaml") as f:
    options = yaml.safe_load(f)["options"]
options.update(ND_EXTRA_MUSIC_FOLDERS="/share/Music With Space",
               ND_ENABLEEXTERNALSERVICES=False, ND_SCANNER_EXTRACTOR="ffmpeg")
with open(sys.argv[1], "w") as f:
    json.dump(options, f)
PY
# Synthetic noise fixture, no real music or user files.
docker run --rm --entrypoint /usr/bin/ffmpeg -v "$work/share:/share" "$image" \
  -v error -f lavfi -i "anoisesrc=d=10:r=44100" \
  -ac 2 -metadata title=SecurityFixture -metadata artist=CI -metadata album=CI \
  "/share/Music With Space/fixture.flac"

/usr/bin/python3 navidrome/tests/fake_supervisor.py "$work/data/options.json" &
mock_pid=$!
sudo apparmor_parser --replace --skip-cache navidrome/apparmor.txt
common=(--security-opt apparmor=navidrome_addon
  --add-host host.docker.internal:host-gateway
  -e SUPERVISOR_API=http://host.docker.internal:18765
  -e SUPERVISOR_TOKEN=synthetic-test-token -e HASSIO_TOKEN=synthetic-test-token
  -v "$work/data:/data" -v "$work/media:/media" -v "$work/share:/share"
  -v "$work/config:/config" -v "$work/homeassistant:/homeassistant")

start() {
  docker run -d --name "$name" "${common[@]}" \
    -p 127.0.0.1:4533:4533 "$image"
}
ready() {
  for _ in $(seq 1 90); do
    [[ "$(docker inspect -f '{{.State.Running}}' "$name")" == true ]] || return 1
    if curl -sf "$base/ping" >/dev/null && \
       [[ "$(docker inspect -f '{{.State.Health.Status}}' "$name")" == healthy ]]; then
      local pid
      pid="$(docker inspect -f '{{.State.Pid}}' "$name")"
      [[ "$(sudo cat "/proc/$pid/attr/current")" == "navidrome_addon//runtime (enforce)" ]] || return 1
      # Root on the runner can verify the actual server environment.
      if sudo cat "/proc/$pid/environ" | tr '\0' '\n' | grep -E '^(SUPERVISOR_TOKEN|HASSIO_TOKEN)=' >/dev/null; then
        echo "Unexpected Supervisor credential in runtime environment" >&2
        return 1
      fi
      return 0
    fi
    sleep 1
  done
  return 1
}
start
ready
test -L "$work/media/music/Music With Space"
password="$(openssl rand -hex 16)"
curl -sf -o /dev/null -H 'Content-Type: application/json' \
  -d "{\"username\":\"ci\",\"password\":\"$password\"}" "$base/auth/createAdmin"
# Subsonic token auth; no real user credentials.
salt="$(openssl rand -hex 8)"
token="$(printf '%s' "$password$salt" | md5sum | cut -d' ' -f1)"
auth="u=ci&t=$token&s=$salt&v=1.16.1&c=ci&f=json"
song=""
for _ in $(seq 1 60); do
  song="$(curl -sf "$base/rest/search3?$auth&query=SecurityFixture" \
    | jq -r '."subsonic-response".searchResult3.song[0].id // empty')"
  [[ -n "$song" ]] && break
  sleep 1
done
[[ -n "$song" ]]
# Exercise all four existing choices. Upstream may resolve OGG to Opus.
for format in mp3 opus aac ogg; do
  curl -sf "$base/rest/stream?$auth&id=$song&maxBitRate=128&format=$format" -o "$work/$format"
  [[ "$(stat -c %s "$work/$format")" -gt 1000 ]]
  # Check the result is actual decodable audio, not an API error document.
  codec="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name \
    -of csv=p=0 "$work/$format")"
  case "$format:$codec" in mp3:mp3|opus:opus|aac:aac|ogg:vorbis|ogg:opus) ;; *) exit 1 ;; esac
done
docker stop -t 25 "$name"
[[ "$(docker inspect -f '{{.State.ExitCode}}' "$name")" == 0 ]]
docker start "$name"
ready
curl -sf "$base/rest/ping?$auth" | jq -e '."subsonic-response".status == "ok"'
docker stop -t 25 "$name"
[[ "$(docker inspect -f '{{.State.ExitCode}}' "$name")" == 0 ]]
docker rm "$name"

# Migration from the legacy app_config path into a fresh /data/custom-db.
mkdir -p "$work/config/addons_config/navidrome"
sudo cp -a "$work/data/navidrome.db" "$work/config/addons_config/navidrome/"
sudo rm -f "$work/data/navidrome.db" "$work/data/navidrome.db-wal" "$work/data/navidrome.db-shm"
sudo python3 - "$work/data/options.json" <<'PY'
import json
import sys
from pathlib import Path
p = Path(sys.argv[1])
cfg = json.loads(p.read_text())
cfg["ND_DATAFOLDER"] = "/data/custom-db"
p.write_text(json.dumps(cfg))
PY
start
ready
curl -sf "$base/rest/ping?$auth" | jq -e '."subsonic-response".status == "ok"'
sudo test -f "$work/data/custom-db/navidrome.db"
docker stop -t 25 "$name"
[[ "$(docker inspect -f '{{.State.ExitCode}}' "$name")" == 0 ]]
docker rm "$name"

# Positive witness: fixtures exist and are readable without the candidate policy.
docker run --rm --security-opt apparmor=unconfined \
  -v "$work/homeassistant:/homeassistant" --entrypoint /bin/cat "$image" \
  /homeassistant/secrets.yaml /homeassistant/.storage/auth >/dev/null

# Substitute a static probe at the same executable path. The actual wrapper
# still runs unchanged so the probe must enter the same child profile.
gcc -static -Wall -Wextra -Werror -O2 navidrome/tests/security_probe.c -o "$work/probe"
docker run --rm --name "$name" "${common[@]}" \
  -v "$work/probe:/app/navidrome:ro" "$image"

# Verify the kernel recorded explicit denials for our synthetic secret and shell.
audit="$(sudo dmesg | grep 'apparmor="DENIED"' | grep 'profile="navidrome_addon//runtime"' || true)"
for path in /homeassistant/secrets.yaml /bin/bash; do
  grep -F "name=\"$path\"" <<<"$audit"
done
echo "Navidrome native runtime security smoke passed"
