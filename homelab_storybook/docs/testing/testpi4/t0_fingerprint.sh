#!/bin/sh
# T0 system fingerprint for the TestPi4. READ ONLY: it changes nothing and writes no file.
#
# Run it in the "Terminal & SSH" app of the test device (or over SSH on the device), for example:  sh t0_fingerprint.sh
# It works in sh, bash and zsh. It prints a redacted report: no hostname, no IP or MAC address, no serial number, no token.
# Copy the output into testpi4-system-fingerprint.redacted.md.

first_line() {  # print the first readable file of the arguments, without errors
  for f in "$@"; do
    if [ -r "$f" ]; then tr -d '\0' <"$f" | head -1; return 0; fi
  done
  return 1
}

echo "# TestPi4 system fingerprint (redacted)"
echo
echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
MODEL=$(first_line /sys/firmware/devicetree/base/model /proc/device-tree/model)
[ -z "$MODEL" ] && MODEL=$(sed -n 's/^Model[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo | head -1)
echo "device_model: ${MODEL:-unknown}"
echo "architecture: $(uname -m)"
echo "kernel: $(uname -r)"
awk '/MemTotal/ {printf "ram_total_mib: %d\n", $2/1024} /MemAvailable/ {printf "ram_available_mib: %d\n", $2/1024} /SwapTotal/ {printf "swap_total_mib: %d\n", $2/1024}' /proc/meminfo
echo "cpu_cores: $(grep -c '^processor' /proc/cpuinfo)"
echo "load_average: $(cut -d' ' -f1-3 /proc/loadavg)"
echo "uptime_hours: $(awk '{printf "%.1f", $1/3600}' /proc/uptime)"
if command -v vcgencmd >/dev/null 2>&1; then
  echo "cpu_temperature: $(vcgencmd measure_temp 2>/dev/null)"
  echo "throttled_flags: $(vcgencmd get_throttled 2>/dev/null)"
fi
echo
echo "## storage (sizes only)"
df -h / 2>/dev/null | awk 'NR==1 || NR==2 {print $2, $3, $4, $5, $6}'
[ -d /mnt/data ] && df -h /mnt/data 2>/dev/null | awk 'NR==2 {print $2, $3, $4, $5, $6}'
ROOT_SRC=$(awk '$2=="/" && $1 !~ /^(overlay|rootfs|none)$/ {print $1; exit}' /proc/mounts 2>/dev/null)
[ -z "$ROOT_SRC" ] && ROOT_SRC=$(awk '$2=="/mnt/data" {print $1; exit}' /proc/mounts 2>/dev/null)
case "$ROOT_SRC" in
  *mmcblk*) KIND=sd_card ;;
  *nvme*)   KIND=nvme ;;
  /dev/sd*) KIND=usb_or_sata ;;
  *)        KIND=unknown ;;
esac
echo "data_device_kind: $KIND"
echo
echo "## Home Assistant (versions only)"
if command -v ha >/dev/null 2>&1; then
  # one explicit call per command: zsh does not split an unquoted variable into words
  for part in core supervisor os; do
    echo "### ha $part info"
    ha "$part" info 2>/dev/null | grep -E '^(version|version_latest|channel|healthy|supported|board|state|arch|machine|update_available):' | sed 's/^/  /'
  done
else
  echo "ha CLI not found: run this in the Terminal & SSH app, or note the versions from Settings > System > Repairs > System information."
fi
echo
echo "## not collected on purpose"
echo "hostname, IP and MAC addresses, serial numbers, users, tokens, installed apps and integrations, entity names."
