# T5 plan: performance and resources on the TestPi4

Status: **stage 0 and 1 done on 2026-11-19 (see performance-report.md); stage 2 done on 2026-11-19 (synthetic, on the Pi CPU); stage 3 (24 h soak) not run.** Start only after a clear go from the person who owns the device.
Device: Raspberry Pi 4 Model B, **4 GB RAM**, HAOS 18.5, Core 2026.11.1 (see the T0 fingerprint). Every number is a 4 GB result and says nothing
about the 8 GB device. The storage medium of the TestPi4 is still unknown and is recorded first (step 0).

## What T5 has to answer

| Question | Budget (development goal, not a guarantee) | Where it comes from |
|---|---|---|
| Idle memory of the app | at most 250 MiB | spec, performance-report.md |
| Memory during a scan | at most 500 MiB | spec |
| List call, p95 after warm-up | below 750 ms | spec |
| Core is not squeezed | `ha core stats` memory stays within 5 points of the idle value, no restart | stop rule in `t2-install-plan.md` |
| Disk growth | database plus WAL stay bounded; free space never below 10 GB on this device | resource guard |
| Soak | memory flat over 24 h (no steady climb), no error lines, no restart of the app | spec |

Already known on this device (not a load test): about 42 to 47 MiB idle, 1 to 7 % CPU during a scan of 113 objects, Core 11.5 %, 46 GB free.
The real installation is small (20 documented objects, 113 inventory objects), so it cannot show the large-installation behaviour. That is why stage 2 exists.

## Stage 0: facts (5 minutes, read only)

- Storage medium and size of the TestPi4 (`lsblk`, `ha os info`); this decides how to read the write numbers.
- Baseline: `ha apps stats local_homelab_storybook`, `ha core stats`, `df -h /`, `uptime`, host temperature if exposed.

## Stage 1: real data on the device (30 minutes, no extra software)

Uses only the app as installed and the Home Assistant UI.

1. Idle: 5 minutes after a restart, three `ha apps stats` samples one minute apart.
2. Scan: press "Scan now", sample `ha apps stats` every 2 seconds for the duration (a short loop in the SSH add-on); record scan time from the journal.
3. Event burst: create and delete three empty areas within a minute; expect one debounced rescan, not three.
4. Export and restore of an export once more, sampling memory during both.
5. UI latency: open the Overview, Devices and Search in the browser pane and note the page load time shown by the browser.

Output: a table of idle, scan, export and restore memory, CPU and duration.

## Stage 2: synthetic load on the Pi's CPU (60 to 90 minutes, needs a go)

The Docker daemon is not reachable (protection mode stays on, it is not changed). So the benchmark `tests/perf/bench.py` runs **inside the SSH add-on
container** (Alpine, Python from `apk`), in a throwaway virtual environment under `/tmp`:

1. Copy `backend/` and `tests/perf/` to `/tmp/sb-bench` by `tar` over SSH; create a venv; `pip install -r requirements.txt` (network access to PyPI needed).
2. Run `python tests/perf/bench.py --sizes 1000 3000 10000 --soak-seconds 180`, output to `/tmp`.
3. Remove `/tmp/sb-bench` afterwards. The SSH add-on itself is not reconfigured.

What this measures: the application code and SQLite on the Pi 4 CPU and storage, with a fake Core in a second process. What it does **not** measure: the AppArmor
profile, the app container's limits, or a real Core. It is labelled that way in the report. It uses CPU and about 150 MiB of RAM for the run; it is stopped at once
if Core memory rises more than 5 points or the load average stays above 3 for more than a minute.

Output: the same tables as `performance-report.md`, with a second set of rows "TestPi4".

## Stage 3: 24 hour soak of the installed app (needs a go, runs unattended)

1. A small sampler script in the SSH add-on (`/share/sb-soak/sample.sh`, started with `nohup`) appends one CSV line every 5 minutes:
   time, `ha apps stats` memory and CPU, `ha core stats` memory, `df` free space, app state, count of `ERROR` lines in the last 5 minutes.
2. The app runs as installed with real traffic: event-driven rescans from normal Home Assistant activity, the daily scan, the 30 s notification loop.
3. After 24 hours: stop the sampler, read the CSV, check the trend (memory at hour 1 versus hour 24), look at the app log and the audit log for `DENIED`.
4. Remove `/share/sb-soak` afterwards.

The window must not contain a deliberate reboot or an update; those stay simulated (see `t2-install-plan.md`).

## Stop rules

Stop and report at once if: Core memory rises above 85 % of its limit or Home Assistant restarts; the app enters a crash loop; free space drops below 10 GB;
`DENIED` lines appear; the load average stays above 3 for more than a minute during stage 2; anything is unclear.

## What changes on the device, and the way back

- Stage 1: nothing besides the app's own data and three empty areas that are deleted again.
- Stage 2: a throwaway directory under `/tmp` of the SSH add-on and a venv; `rm -rf /tmp/sb-bench` removes it (also gone after a restart of the SSH add-on).
- Stage 3: one folder `/share/sb-soak` with a script and a CSV file of a few hundred KiB; `rm -rf /share/sb-soak` removes it.
- The app can be uninstalled at any time; its data is only test data.

## What I need from the owner

- A clear go for stage 1, and a separate go for stage 2 and for stage 3 (stage 3 occupies the device for 24 hours of observation, not of load).
- Confirmation that PyPI access from the SSH add-on is fine for stage 2.
- Nothing else: the SSH key stays as it is until the end of the test; removing it afterwards is the owner's step.

## Report

Results go into `performance-report.md` (new section "TestPi4, 4 GB") and into `acceptance-report.md` (T5 and F16: `pass`, `fail` or `blocked`). If a budget is missed,
the finding is fixed and the stage repeated; the release stays "not releasable" until T0 to T6 are done.
