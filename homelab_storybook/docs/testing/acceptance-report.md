# Acceptance report: release candidate status

**Verdict: not releasable as 1.0.0 yet.** The definition of release needs the TestPi4 gates and a real Home Assistant OS acceptance run.
None of that has happened. Everything below was verified in a Docker based test environment (a real Home Assistant Core 2026.10.4
and Supervisor 2026.11.0 in `ha-testenv`, amd64) or with synthetic fixtures. Nothing here is a Raspberry Pi result.

Legend: **pass** = evidence exists in the stated environment. **partial** = the part that can be checked without the device passed, the rest is open.
**blocked** = needs the TestPi4 or another input that is not available.

## Gates T0 to T6 (spec section 28)

| Gate | Status | Evidence and what is missing |
|---|---|---|
| T0 System fingerprint | pass | Read on 2026-11-19: Raspberry Pi 4 Model B Rev 1.5, HAOS 18.5, Core 2026.11.1, Supervisor 2026.11.0 (supported, healthy), aarch64, **3792 MiB RAM = a 4 GB Pi, not the 8 GB target**, 47 GB free: `testpi4/testpi4-system-fingerprint.redacted.md`. Storage medium not determined. The assistant has no remote access; the person runs the read only helper. |
| T1 API capability probe | blocked on the Pi | The same probe ran against the test Core (`14 supported, 2 denied` at the time) and against 10 contract fixtures: `contract-matrix.md`. |
| T2 Build and Ingress | partial (first install failed on AppArmor, fixed, retest pending) | amd64 image builds, installs, starts and restarts under the real Supervisor with valid options; Ingress peer guard verified; aarch64 image builds and imports under QEMU. Not done: install on the Pi, AppArmor enforce mode, Ingress in a real browser session. |
| T3 Auto documentation and data quality | pass (test environment) | Onboarding, pages, rescans, event scans, notes, search, journal against the real test Core and synthetic data. |
| T4 Privacy, backup, restore | pass (test environment) | Canary secrets across database, exports, logs and API answers; export, dry run, restore, rollback; Supervisor backup and restore of the app. Not done: on the Pi. |
| T5 Performance and soak | partial | 1k, 3k and 10k synthetic entities and a 3 minute soak on a dev machine: `performance-report.md`. Not done: the Pi, the 24 hour soak. |
| T6 Release candidate | blocked | Needs the 24 hour soak and the update test on the device and a green CI run; the preparation and what is open is in `release-prep.md`. |

## Acceptance matrix F01 to F23 (spec section 25)

| ID | Gate | Status | Evidence | Open |
|---|---|---|---|---|
| F01 | Ingress, de/en | partial | Nine modules, deep links, reload, de/en, light/dark and phone layout checked in a browser against the app through a local proxy; `tests/test_frontend.py` (keys, no HTML sinks, relative URLs) | Real Home Assistant Ingress session; `X-Ingress-Path` is not needed because all URLs are relative |
| F02 | Read only transport | pass | `tests/test_readonly_transport.py`; every contract fixture asserts GET only; WebSocket write commands never sent | |
| F03 | Core contract | pass (fixtures, test Core) | `contract-matrix.md`: Core 2026.7, 2026.8, 2026.9+, unknown fields, malformed answers, dropped connection | Other real Core versions, the Pi |
| F04 | Supervisor permission | pass | Default role kept; 403 shows `permission_denied`, no empty inventory, no delete diffs, no guess on another route (`permission_403`) | |
| F05 | Onboarding | pass | `tests/test_sprint_b.py`: first scan creates no journal entries, restart is idempotent, `partial_ready` reachable | |
| F06 | Generated docs | pass | Notes stay byte identical after regeneration; provenance on generated text | |
| F07 | Change diff | pass | Rename, area move, version, removal (needs two scans), reconnect, identical rescan; entity states are not tracked, so a flapping device is no configuration change | |
| F08 | Time travel | pass | Two successful scans comparable; no history before the first scan is implied | |
| F09 | Relationships | pass | Registry edges exact, templates counted as unresolved, child devices; UI automation analysed against the real test Core | YAML automations are not readable through the API and show no references |
| F10 | Privacy | pass | `tests/test_hardening.py` sweeps canary secrets and tokens through database tables, the raw database file, exports, logs and every API answer. A real finding was fixed: DEBUG logging of WebSocket frames | |
| F11 | Documentation health | pass | Separate coverage and quality numbers with `n`, stale and denied handled | |
| F12 | ntfy disabled | pass | Zero requests and zero queued rows while disabled | |
| F13 | ntfy enabled | partial | TLS required, redirects refused, address blocks, pinning, dedup, 429/403/timeout, secret redaction against a mock transport | No real ntfy server, no real certificate chain |
| F14 | Export | pass | Manifest, SHA-256 per file, restricted profile without personal content, not encrypted (stated) | |
| F15 | Restore | pass | Dry run, typed confirmation, damaged and hostile packages rejected, failure leaves the original, swap rollback, scan lock | Disk full on real hardware |
| F16 | Pi performance | blocked | Dev machine numbers only | The Pi. The test device has 4 GB RAM, so results there are 4 GB results and are not evidence for the 8 GB target |
| F17 | HA backup | partial | Supervisor backup of the app and restore in the test environment returned `/data` exactly to the backup point; log confirms the cold backup | Test installed on the Pi |
| F18 | Security UI | partial | CSRF header on every write route, Ingress peer guard, CSP without inline scripts, no HTML sinks, markdown as text, zip slip, SSRF, secrets sweep, cache headers | No external penetration test; DNS rebinding only with a stub resolver |
| F19 | Monorepo CI | partial | Locally green: yamllint, hadolint, shellcheck, actionlint, apparmor profile syntax and s6 baseline, language check, version badge sync, Wiki validator | GHCR multi arch build and Release Please need the CI after a push; `apparmor_parser` needs Linux CI |
| F20 | Deployment | partial | Empty instance, migrations 1 to 6 with data, five `kill -9` runs during writes keep committed notes and integrity | Real power cut on the Pi; no earlier release exists to upgrade from |
| F21 | Module completion | pass | All nine modules have a usable workflow; missing data is shown as not permitted or not collected | Store icon and logo are not made; no wiki page yet |
| F22 | Manual operations | pass | Pages, issues, projects can be created, searched, exported, restored; notes have a version history (newest 50 saves) | |
| F23 | Real TestPi4 | blocked | See T0 to T6 | The Pi |

## Finding from the first install on the TestPi4 (2026-11-19)

- **AppArmor enforce stopped the app at the first start** (`s6-mkdir: unable to mkdir /run/s6: Permission denied`). The profile had been copied from an app that never enforces its own profile. It lacked `/run/{,**} rwk`, used the wrong Python path, did not allow `jq`, `curl`, `uvicorn` and had no UDP for DNS. Rewritten after the proven `restic_backup` profile and guarded by `tests/test_apparmor_profile.py`; the real retest on the device (learning mode first, then enforce) is open. This is the kind of defect that only enforce mode on real hardware shows, which is why T2 cannot be skipped.

## Findings from the earlier rounds (all fixed)

- Debug logging of third party libraries wrote WebSocket frames, including the token and raw Home Assistant answers. Now silenced at any `log_level`.
- Static UI files had no cache header; after an update the browser could mix old scripts with a new backend. Now `no-cache` for UI files and `no-store` for API answers.
- Optional ntfy options with an empty default were rejected by the real Supervisor. Only the switch has a default now.
- A package with damaged bytes inside the archive raised an unhandled error. Now a clean rejection.
- The search index was empty after the upgrade until the next scan. Now filled at start.
- The app list is read from `/addons`. A plain `/apps` is not a Supervisor route (2026.11.0 answers 403 even for the role `manager`).
- Notes had no version history (F22). Added.

## Known limitations and deviations from the spec

- The UI is dependency free ES modules, not React; there is no build step. Alembic is replaced by a small forward only migration runner.
- Snapshots keep versions only when something changed; there are no daily, weekly or monthly retention tiers. Superseded versions are pruned after a year.
- Documents in the spec have `document_revisions` for generated text too; only the person's notes have a history.
- YAML based automations, scripts and scenes cannot be analysed (no config mount in 1.0.0, by design).
- The Supervisor role stays `default`; the app list, backups and host data are shown as not permitted where the Supervisor refuses them.
- No wiki page and no store icon or logo yet.

## How to finish the acceptance

1. T0 is done. Note the storage medium (SD card, USB or NVMe) of the TestPi4 in the fingerprint. Next is a clear go for T2 (install with `INSTALL_PI.md`).
2. After a go for T2: install with `INSTALL_PI.md`, repeat the F-checks marked partial, check AppArmor in enforce mode.
3. Run `tests/perf/bench.py` on the device and the 24 hour soak (T5).
4. Push the branch for the CI checks (F19) after the maintainer reviewed it.

## Check against `appbuildrules_v34.md` (2026-11-19)

Passed: `config.yaml` (arch, `image:`, `password` type, `log_level`, `stage: experimental`, no `build.yaml`), Dockerfile labels and `BUILD_FROM`, s6 `run` and `finish`, AppArmor baseline and `check_apparmor.py`, `apparmor_parser -Q -K`, `check_english_only.py`, `validate_wiki.py`, registration files (`addons.json`, Release Please, labels, version sync, workflow 18, ghcr cleanup, renovate, README table), `backup: cold` with SQLite WAL (section 22), Ingress peer guard (section 18 item 8), no outbound call by default.

Fixed in this round: profile v3 deny rules (`deny network raw`, `deny network packet`, `deny mount`), entry in `THIRD_PARTY_NOTICES.md`. Retested on the TestPi4 in enforce mode: start, restart, cold backup, 0 `DENIED`.

Open (each blocks a release): `icon.png` and `logo.png`, wiki page and hub card, `CHANGELOG.md` with the `# Changelog` header (Release Please creates it after the first push), port 8600 is not yet in the port table of the build rules (section 14, a file outside this repo), update of an app with a loaded profile is untested, the v3 capability list is not copied (the learning log showed no capability need, so none is granted; this stays as a documented deviation).
