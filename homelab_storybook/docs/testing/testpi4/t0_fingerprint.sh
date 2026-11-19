#!/bin/sh
# T0 system fingerprint for the TestPi4. READ ONLY: it changes nothing and writes no file.
#
# Run it in the "Terminal & SSH" app of the test device (or over SSH on the device).
# It prints a redacted report: no hostname, no IP or MAC address, no serial number, no token.
# Copy the output into testpi4-system-fingerprint.redacted.md.

echo "# TestPi4 system fingerprint (redacted)"
echo
echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "device_model: $(tr -d '\0' </proc/device-tree/model 2>/dev/null || echo unknown)"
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
df -h / /mnt/data 2>/dev/null | awk 'NR==1 || /\/$|\/mnt\/data$/ {print $2, $3, $4, $5, $6}'
ROOT_DEV=$(awk '$2=="/mnt/data" {print $1}' /proc/mounts 2>/dev/null | head -1)
[ -n "$ROOT_DEV" ] && echo "data_device_kind: $(case "$ROOT_DEV" in *mmcblk*) echo sd_card;; *nvme*) echo nvme;; *sd*) echo usb_or_sata;; *) echo other;; esac)"
echo
echo "## Home Assistant (versions only)"
if command -v ha >/dev/null 2>&1; then
  for what in "core info" "supervisor info" "os info"; do
    echo "### ha $what"
    ha $what --raw-json 2>/dev/null | sed 's/,/\n/g' | grep -E '"(version|version_latest|channel|healthy|supported|board|state|arch|machine)"' | sed 's/[{}]//g'
  done
else
  echo "ha CLI not found: run this in the Terminal & SSH app, or note versions from Settings > System > Repairs > System information."
fi
echo
echo "## not collected on purpose"
echo "hostname, IP and MAC addresses, serial numbers, users, tokens, installed apps and integrations, entity names."
