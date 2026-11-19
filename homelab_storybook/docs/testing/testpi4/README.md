# TestPi4 validation

The spec requires validation on a real Raspberry Pi 4 (`TestPi4`). **None of the gates below has been run on that device yet.**
This page is the checklist. Reports from the device go next to this file, redacted (no hostnames, addresses, serial numbers,
tokens or entity names) and with reproducible commands.

## Rules

- `TestPi4` is a test target, never the productive system. Do not connect it to production brokers, controllers or ntfy topics.
- T0 and T1 only read. The app is installed only after a clear go for T2, with a way back (uninstall, restore the backup).
- No reboots, resets, upgrades, power cuts or full disks on the device. Those are simulated.
- A gate that was not run is `blocked`, never skipped silently.

## Gates and what is needed

| Gate | What to do | Evidence file | Status |
|---|---|---|---|
| T0 System fingerprint | Run `t0_fingerprint.sh` on the device (read only) | `testpi4-system-fingerprint.redacted.md` | done (2026-11-19): Pi 4 Model B, HAOS 18.5, Core 2026.11.1, **4 GB RAM** |
| T1 API capability probe | Install nothing. Use the app on a test installation, or its capability matrix from the Health page | `testpi4-api-capabilities.redacted.json` | blocked |
| T2 Build and Ingress | Local build on the Pi (`INSTALL_PI.md`), Ingress, assets, AppArmor enforce. Plan: `t2-install-plan.md` | build log, redacted screenshots, rollback note | first start failed on AppArmor (profile fixed); retest in learning mode, see `t2-install-plan.md` section H |
| T3 Auto documentation and data quality | Onboarding, pages, rescans, notes, search, journal on the device | `testpi4-functional-results.md` | blocked |
| T4 Privacy, backup, restore | Export, validate, restore on disposable data; HA app backup and restore | `testpi4-security-checklist.md` | blocked |
| T5 Performance and soak | `tests/perf/bench.py` on the device, 24 hour soak, watch RSS and disk | `testpi4-performance-report.md` | blocked |
| T6 Release candidate | All of F01 to F23 with evidence | `testpi4-acceptance-report.md` | blocked |

What already exists without the Pi: `../acceptance-report.md` (gate by gate with evidence from the Docker test environment),
`../contract-matrix.md` and `../performance-report.md` (development machine, not a Pi).

## The device is a 4 GB Pi

The T0 run showed 3792 MiB of RAM: a **4 GB** Raspberry Pi 4. Measurements there are 4 GB results and are never 8 GB evidence.

## How to start (T0)

1. Open the Terminal & SSH app on the test device.
2. Run it with `sh` (copy the file there and run `sh t0_fingerprint.sh`, or paste its content into `sh`). It also works in zsh and bash. It prints a redacted report and writes nothing.
3. Save the output as `testpi4-system-fingerprint.redacted.md` and check it for anything private before sharing.
4. If the device is not a Pi 4 with 8 GB, say so in every later report. Measurements on another RAM size are not 8 GB evidence.
