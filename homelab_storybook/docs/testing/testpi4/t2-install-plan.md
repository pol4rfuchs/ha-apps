# T2 plan: install on the TestPi4, measure, and the way back

Status: **plan only. Nothing has been installed.** Start only after a clear go from the person who owns the device.
The device is a Raspberry Pi 4 Model B with **4 GB RAM**, HAOS 18.5, Core 2026.11.1, Supervisor 2026.11.0 (see the T0 fingerprint).
Everything measured is a 4 GB result.

## What this touches, and what it never touches

- It adds one local app, `homelab_storybook` (own folder `/addons/homelab_storybook`, own `/data`, internal port 8600, Ingress only).
- The app only reads Home Assistant and the Supervisor. It writes only into its own `/data`. It sends no network message while ntfy is off (default).
- It does not change integrations, devices, automations, users, network settings or other apps. Do not install other things during the test.
- No reboot, upgrade, factory reset, power cut or full disk is part of this plan. Those stay simulated.

## Stop rules (abort and go to the rollback)

Stop at once if any of these happens:

- Home Assistant Core restarts without a reason, becomes slow, or `ha core stats` shows memory use above 85 % of the limit for more than a few minutes.
- The app is in a crash loop (state `started` then `error` or `stopped` again and again).
- Free disk space drops below 10 GB.
- The host log shows a flood of `apparmor="DENIED"` lines for this app.
- You are unsure about anything on the device.

## A. Before (preparation, 10 minutes)

1. Make a **full Home Assistant backup** (Settings > System > Backups > Create backup, full). Keep the file somewhere off the Pi as well. This is the safety net for the whole device, not only the app.
2. Write down the list of installed apps and their versions (Settings > Apps), and the Core, Supervisor and OS versions. It is used afterwards to prove nothing else changed.
3. Note the storage medium (SD card, USB SSD, NVMe) and, if you can, its size. It was not detected in T0.
4. Make sure you can reach the `addons` folder: either the Samba share `addons`, or SSH with `scp`. If neither is set up, say so; do not enable remote services without thinking about it.
5. Pick a quiet time. The first build of the image runs on the Pi and uses CPU and memory for a few minutes.

## B. Install (T2)

1. Copy the folder `homelab_storybook` (from `homelab_storybook_pi`) into `/addons/` so that `/addons/homelab_storybook/config.yaml` exists. The folder already has no `image:` line, so the Supervisor builds it locally.
2. Home Assistant: Settings > Apps > App Store > menu (top right) > Check for updates. "HomeLab Storybook" appears under "Local apps".
3. Install it. The build downloads the base image and installs Python packages; expect several minutes. Watch the Pi (`ha core stats`, `ha apps logs local_homelab_storybook`) while it runs.
4. Start it. In the app info page leave "Start on boot" and "Watchdog" as they are. "Protection mode" stays on.
5. Open the "Storybook" entry in the sidebar (administrators only).

Record for the report: the build duration, whether it built without errors, the log of the first start (`ha apps logs local_homelab_storybook -n 60`; no `ERROR`, no `Traceback`), and whether `ha apps info local_homelab_storybook` shows `apparmor: profile`.

## C. Checks on the device

**T1: capability matrix.** In the app: tick the box, run the first scan, open the Overview, then "Details and all findings". The table "Data sources and permissions" is the capability matrix of this device. Send it as a screenshot or copy the table. Expected with the default role: app list and backups refused.

**T2: Ingress and AppArmor.**
- The page loads under Ingress on the Pi, in a desktop browser and on a phone; reload on a deep link such as the Settings page.
- AppArmor enforce: after start, export, and restore, look at the host log (Settings > System > Logs > Host, or `ha host logs | grep -i apparmor`). Any `DENIED` line that names `homelab_storybook` is a finding. Do not change the profile yourself. Send me the lines.

**T3: functional.** Run through `INSTALL_PI.md` steps 1 to 6 (scan, devices, automations, journal, search, notes and notes history, own pages, issues, projects). Then change something harmless in Home Assistant (create and rename an area), wait about a minute, and check the journal.

**T4: privacy, backup, restore.**
- Create an export with your own content, download it, change a note, upload the file, check it, restore with `RESTORE`. The change must be gone and `/data/backups` must hold the pre-restore backup.
- Create a Home Assistant backup of the app only (Settings > System > Backups, partial, select only HomeLab Storybook). Change a note. Restore that backup for the app only. The note must be back to the earlier text. The log shows a cold backup (the app is stopped and started by the Supervisor).
- Look at the exported ZIP: no tokens, serial numbers or MAC addresses (the tests check this; a quick look on real data is welcome).

## D. Measurements (a first look for T5)

Run these in the Terminal app. They only read.

```sh
ha apps stats local_homelab_storybook     # memory_usage, memory_percent, cpu_percent
ha core stats                              # to see that Home Assistant itself is not squeezed
df -h /                                    # free disk space
```

Take them at three moments and write the numbers down: idle (5 minutes after start), during a scan ("Scan now" in the journal; run `ha apps stats` a few times while it runs), and after a restore. The Settings page also shows disk, database size and the app's memory.

The 24 hour soak and the synthetic load script (`tests/perf/bench.py`) are separate and need a clear go; they are not part of this install.

## E. Rollback (the way back)

1. Settings > Apps > HomeLab Storybook > **Uninstall** (choose to delete the app data when asked).
2. Delete the folder `/addons/homelab_storybook` (Samba or SSH), then Apps > App Store > Check for updates once.
3. Check that nothing else changed: the list of apps and versions, and Core, Supervisor and OS versions match the notes from step A.2.
4. Only if Home Assistant itself is damaged (it should not be): restore the full backup from A.1.

The app keeps its data in its own `/data`. Uninstalling removes it, so export first if you want to keep what the test created.

## F. What to send back, and what happens with it

Send (redacted: no hostnames, IP addresses, tokens or private entity names):

- the build duration and the first start log lines,
- the capability matrix table,
- the host log lines that mention AppArmor (or "none"),
- the numbers from section D,
- what worked and what did not, per step.

These go into `testpi4-functional-results.md`, `testpi4-security-checklist.md`, `testpi4-api-capabilities.redacted.json` and the acceptance report, each gate marked `pass`, `fail` or `blocked`. The release stays blocked until T0 to T6 are done and the findings are fixed.

## G. Risks to expect

- **Build on 4 GB:** slower than on a PC; if the build runs out of memory, stop and tell me, we then pre-build the image elsewhere instead.
- **AppArmor enforce is untested:** a profile problem would show as a crash loop or `DENIED` lines. Stop and send the logs; do not disable AppArmor on your own.
- **Real Home Assistant data:** the app reads this device's own registries. Entity names can be private; blur them in screenshots you share.

## H. Finding from the first start: AppArmor (fixed, retest needed)

The first start on the device failed at once:

```
s6-mkdir: warning: unable to mkdir /run/s6: Permission denied
s6-mkdir: warning: unable to mkdir /run/service: Permission denied
s6-overlay-suexec: fatal: child failed with exit code 111
```

Cause: the AppArmor profile was copied from an app that runs with `apparmor: false`, so it had never been enforced anywhere. It lacked
`/run/{,**} rwk` (s6 could not create its directories), it allowed Python under `/usr/bin` while the image keeps it under `/usr/local`, it did
not allow `jq`, `curl` and `uvicorn`, and it had no UDP for DNS. The test environment could not show this because AppArmor is off there.
The profile now follows the one of `restic_backup`, which is proven on a Pi, and `tests/test_apparmor_profile.py` guards these lines.

Retest, in a **learning mode first** (nothing is blocked, everything that would have been blocked is logged):

1. In the app page: uninstall `HomeLab Storybook` (delete the data, nothing is stored yet).
2. Replace the folder `/addons/homelab_storybook` with the new one from `homelab_storybook_pi`. It contains the profile with the flag `complain`.
   `apparmor.enforce.txt` (outside the folder) is the final profile; it is swapped in after the learning round.
3. Check for updates in the App Store, install, start. This time the app should start.
4. Use the app: first scan, search, export, restore, restart the app once, start a Supervisor backup of the app.
5. Collect the lines the profile would have blocked and send them to me (they contain no private data):

   ```sh
   ha host logs | grep -i 'apparmor="ALLOWED"' | grep -i homelab_storybook | sed 's/^.*apparmor=/apparmor=/' | sort | uniq -c | sort -rn | head -40
   ```

6. I add the missing rules, you replace the profile with the enforce version, and the same steps run again. Only a run without `DENIED` lines
   in enforce mode counts as passed.

## I. Result of the retest on the TestPi4 (4 GB), 2026-11-19

- Learning mode with profile v2: no `ALLOWED` lines after start, scan, app restart, Supervisor backup (cold) and restore of the app.
- Enforce mode (profile without `complain`): app starts, `apparmor: profile`, restart, backup and restore of the app run, **0 `DENIED` lines**.
- Idle: app 42 MiB (1.1 %), Core 11.5 %, 46.6 GB free. Backup of the app 40.8 MB.
- Not covered by this run (the Ingress guard refuses every caller except the Supervisor, so it needs the browser): search, export, restore of an export, notes history. Open until done in the UI.

## J. Defects found by reading the app log on the TestPi4 (both fixed, retested on the device)

- `GET /maintenance/status` returned 500: the WAL file vanished between listing and stat (checkpoint race). Now tolerated.
- The background loop logged `AttributeError` every cycle: the middleware function `guard` shadowed the `guard` module, so the daily prune never ran. Fixed (`resource_guard`), test added. The log now names file and line of a failing background step, never the message.
- After the fix: no `Background step failed`, no `ERROR`, no `DENIED` after the last profile load (three older `DENIED` lines belong to the first, broken profile).

## K. Browser checks on the TestPi4 (2026-11-19, done by the owner, log read afterwards)

- First scan: completed. Capability matrix: 14 supported, 2 not permitted (`supervisor/app_list`, `supervisor/backup_list`: `http_403`, expected for the default role), 1 not collected. Discovery coverage 82 %, documentation quality 79 % (20 objects).
- Export "user content", download, validate (`POST /imports/validate` 200), restore (`POST /imports/1/apply` 200): the preview showed the expected differences (21 vs 20 documents, 1 vs 0 revisions). The owner reports the result as fine.
- Log after the restore: no `ERROR`, no `Traceback`, no `Background step failed`, no `DENIED` or `ALLOWED` line since the last profile load. App 45 MiB, Core 11.5 %, 46.7 GB free.
- Not yet confirmed: search, notes history, change journal after a real change, restart after restore, pre-restore backup listing.

## L. Browser checks done by the assistant on the TestPi4 (2026-11-19, signed-in browser pane)

- German UI loads under Ingress (reached through the HA sidebar path `/app/local_homelab_storybook`), all views render.
- Backup and recovery page: shows the Supervisor backup list as "not permitted" with the runbook hint (expected for the default role); after the restore the export list is empty because the database was replaced.
- Own page: created "Testseite Verlauf" with text one, saved text two, history shows revision 1 with text one, "load into editor" puts it back into the editor without saving. Pass.
- Change journal: created an empty area in Home Assistant; about one minute later the journal showed "added area:sb_testbereich" as "to review" (event-driven rescan). Pass.
- Deleted the empty test area again (Home Assistant is back to its three areas). Manual scan works; a second manual scan inside 15 minutes is refused with the hint "once per 15 minutes". Removal confirmation after two scans: see result below.
- Restart of the app after the restore: state started, `apparmor: profile`, database ready, no error.
- Left on the device: the page "Testseite Verlauf" (the permanent delete button showed no confirmation in the test, not verified).
- Result of the removal check: after the area was deleted, the second scan (22:11, 4th run, manual, after the 15 minute limit) recorded "removed area:sb_testbereich" as "to review". The first scan after the deletion recorded nothing, as designed (two scans confirm a removal). Pass.
- Log and AppArmor after all browser steps: no `ERROR`, no `Traceback`, no `500`, no `DENIED`.
