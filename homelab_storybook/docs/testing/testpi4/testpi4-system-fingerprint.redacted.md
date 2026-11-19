# TestPi4 system fingerprint (redacted)

Status of gate T0: **partly done.** Hardware facts were read on 2026-11-19. The Home Assistant, Supervisor and OS versions and the
exact board model are still missing: the first run happened in `zsh`, which did not split the version commands, and the board model file
does not exist in that shell. The helper script was fixed; a second run is needed for those lines.

Collected by the person running the device (read only helper `t0_fingerprint.sh`), nothing private in it.

| Item | Value |
|---|---|
| Date (UTC) | 2026-11-19T18:12:40Z |
| Architecture | aarch64 |
| Kernel | 6.18.59-haos-raspi (Home Assistant OS) |
| CPU cores | 4 |
| RAM total | **3792 MiB, so this is a 4 GB Raspberry Pi 4, not the 8 GB target** |
| RAM available at the time | 2959 MiB |
| Swap | 1251 MiB |
| Load average (1, 5, 15 min) | 0.08, 0.13, 0.09 |
| Uptime | 1.4 hours |
| Root filesystem | 57.9 GB total, 8.1 GB used, 47.4 GB free (15 %) |
| Storage medium | not yet known (SD card, USB or NVMe) |
| Board model | not yet known |
| Core, Supervisor, OS versions | not yet collected |

## What this means for the other gates

- The spec's resource budgets were written for an 8 GB Pi 4. Every measurement on this device must be labelled as a **4 GB** result and must not be quoted as 8 GB evidence.
- The measured peak memory of the app on a development machine was 92 MiB at 10 000 synthetic entities, so the budgets (idle 250 MiB, sync 500 MiB) leave room even on 4 GB, but only a measurement on this device can confirm it.
- About 2.9 GB of RAM were free with Home Assistant running, and 47 GB of disk are free: enough for the app, its database and the export and backup files.
- The storage medium matters for the soak test (write wear on an SD card) and for the speed of scans; please note it in the next run.
