# TestPi4 system fingerprint (redacted)

Gate T0: **done** (read only). Collected on 2026-11-19 by the person running the device with `t0_fingerprint.sh`. Nothing private is in it
(no hostname, addresses, serial numbers or tokens).

| Item | Value |
|---|---|
| Date (UTC) | 2026-11-19T18:32:37Z |
| Board | Raspberry Pi 4 Model B Rev 1.5 (`rpi4-64`) |
| Architecture | aarch64 |
| Home Assistant OS | 18.5 (up to date) |
| Kernel | 6.18.59-haos-raspi |
| Home Assistant Core | 2026.11.1 (2026.11.2 available) |
| Supervisor | 2026.11.0, channel stable, healthy, supported |
| CPU cores | 4 |
| RAM total | **3792 MiB: a 4 GB Pi 4, not the 8 GB target** |
| RAM available at the time | 2963 MiB |
| Swap | 1251 MiB |
| Load average (1, 5, 15 min) | 0.30, 0.09, 0.08 |
| Uptime | 1.7 hours |
| Root filesystem | 57.9 GB total, 8.1 GB used, 47.4 GB free (15 %) |
| Storage medium | not determined by the helper (SD card, USB or NVMe); to be noted by the person running the device |

## What this means for the other gates

- The spec's resource budgets are written for an 8 GB Pi 4. Every measurement on this device is a **4 GB** result and is never 8 GB evidence.
- On a development machine the app's peak memory was 92 MiB at 10 000 synthetic entities. The budgets (idle 250 MiB, sync 500 MiB) leave room on 4 GB, but only a measurement on this device confirms it.
- With Home Assistant running, about 2.9 GB of RAM and 47 GB of disk are free: enough for the app, its database, exports and backups.
- Core 2026.11.1 is newer than the Core of the Docker test environment (2026.10.4) and falls into the `core_2026_9_plus` contract fixture. This Supervisor reports `supported: true`; the test environment's does not.
- The storage medium matters for the soak test (write wear on an SD card) and for scan speed.
