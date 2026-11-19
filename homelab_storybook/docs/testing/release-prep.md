# Release preparation (state 2026-11-19)

Nothing here releases anything. Nothing has been pushed. The app stays **not releasable** until the gates below are closed.
All device results so far come from the TestPi4 (4 GB). The 24 hour soak is planned on the real target device and is not started.

## 1. Gate T6, release candidate: what has to be true

| # | Condition | State |
|---|---|---|
| 1 | T0 to T5 `pass` on the device | T0 to T4 pass on the TestPi4, T5 stages 0 to 2 pass, **stage 3 (24 h soak) open** |
| 2 | Enforce-mode AppArmor run without `DENIED` | done on the TestPi4: start, restart, cold backup, restore of the app |
| 3 | Update of the app with a loaded profile | **open**, see section 3 |
| 4 | Capability matrix reviewed with the real role | done (14 supported, 2 not permitted by design, 1 not collected) |
| 5 | Rules check (`appbuildrules_v34.md`) | done, see `acceptance-report.md`; port entry and assets below |
| 6 | Icon and logo | draft files exist (`icon.png`, `logo.png`); the owner decides on the final artwork |
| 7 | Wiki page and hub card | done (`wiki/homelab-storybook/`, hub card added); `validate_wiki.py` passes |
| 8 | `CHANGELOG.md` header | file with `# Changelog` exists; Release Please writes the entries after the first push |
| 9 | CI green on a pull request | **open**, runs only after a push, see section 4 |
| 10 | Findings of all earlier rounds fixed | yes; open findings are listed in `acceptance-report.md` |

T6 is closed by the owner after rows 1, 3 and 9 are done. Then the status in `acceptance-report.md` changes from "blocked" to "pass".

## 2. Port 8600 for the port table (rules section 14)

The table lives in the owner's rules file, not in this repository. Proposed row, in port order, between 8599 and 9987:

```
| 8600                                                          | tcp     | homelab_storybook (Ingress only, no host port) |
```

Checked against every `config.yaml` in the repository and the table: no other app uses 8600.

## 3. What was not tested yet, and how it gets tested

| Item | Why open | How to close it |
|---|---|---|
| Update of the app with a loaded profile | needs two versions; only one was built so far | On the TestPi4: raise the version in `config.yaml`, replace `/addons/homelab_storybook`, `ha store reload`, `ha apps update`; expect `state: started`, `apparmor: profile`, schema version unchanged or migrated (a `.bak-v<N>` file appears), 0 `DENIED` lines. Rollback: reinstall the previous folder. |
| ntfy against a real server | the delivery path is tested only against a local test server | Needs a real HTTPS ntfy address and topic from the owner (its own server, not a public one). Turn it on in the options, use "Send test message", check one message arrives with counts only and that the log contains no token. Turn it off again. |
| Pre-restore backup | the app does not list `/data/backups` in the UI; the file is checked by `tests/test_transfer.py` (exists, holds the old state, byte-for-byte rollback) | On the device it is visible only inside the app container, which is not reachable without disabling protection mode. Accept the unit test as the proof, or look into a Supervisor backup of the app after a restore. |
| "Delete page permanently" | the click opens a browser confirm dialog; the test browser dismisses it, so the page stayed. Not a defect. The API call needs `confirm=true` and is covered by `tests/test_sprint_d.py` and `tests/test_search_guard.py` | The owner clicks it once in a normal browser and confirms. |
| Restore of an export, memory sampled | the test browser cannot choose a local file | The owner restores once while `ha apps stats` runs, or the measurement is dropped. |

## 4. CI and push (nothing pushed yet)

Done locally, all green: 169 tests, `scripts/check_apparmor.py`, `apparmor_parser -Q -K`, `scripts/check_english_only.py`, `scripts/validate_wiki.py`,
hadolint, yamllint, JSON syntax of `addons.json`, `release-please-config.json`, `.release-please-manifest.json`, `renovate.json`, `.github/version-sync.json`.

What runs after a push or pull request and has never run for this app: Docker build for both architectures and GHCR publish (workflows 02, 03), Release Please (05),
gitleaks (06), Python tests (11), actionlint (14), PR title check (18; scope `homelab_storybook` is allowed), wiki drift and validation (20, 21), AppArmor check (29).

Steps, each needing the owner's go:

1. Decide how the branch `feat/homelab-storybook` goes up (a pull request into `main`; the title must match `feat(homelab_storybook): ...`).
2. Push the branch. Watch the checks; fix what turns red before anything else.
3. `image:` in `config.yaml` points to `ghcr.io/pol4rfuchs/homelab_storybook`; the image only exists after the first publish, so until then the Pi package builds locally without the `image:` line.
4. Only after the pull request is merged and Release Please has made its release does a store installation become possible.

## 5. What only the owner can do

- Final icon and logo artwork.
- The port table row in the rules file.
- The 24 hour soak on the real device (plan: `testpi4/t5-plan.md`, stage 3, with the sampler script kept outside the app).
- A real ntfy address for the delivery test, and one browser click for the delete confirmation.
- Remove the SSH key `claude-ha-test` from the SSH app configuration of the TestPi4 when the test is over.
- Any push, merge or release.
