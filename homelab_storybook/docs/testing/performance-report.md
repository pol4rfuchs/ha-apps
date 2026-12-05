# Performance report (development measurement)

**This is not a Raspberry Pi result.** It was measured with synthetic data in a Docker container on a development PC (Linux, Python 3.13.18, limited to 1 CPU and 512 MiB). The gate T5 / F16 needs the same script on the real device. Until then the budgets below are met on this machine only, and nothing here may be quoted as a Pi or 8 GB result.

Reproduce: `python tests/perf/bench.py --sizes 1000 3000 10000 --soak-seconds 180` (fake Core in its own process, so only the app's memory is counted).

## Scan, memory and size

| Entities | Devices | Automations | First scan | Repeat scan | Scan with 100 changes | Peak RSS | DB after first scan | Export | Restore build |
|---|---|---|---|---|---|---|---|---|---|
| 1000 | 166 | 100 | 3.05 s | 2.66 s | 2.65 s | 57.0 MiB | 2.12 MiB | 0.2 s (0.15 MiB) | 1.01 s |
| 3000 | 500 | 300 | 7.95 s | 7.74 s | 7.77 s | 66.3 MiB | 6.02 MiB | 0.57 s (0.41 MiB) | 2.76 s |
| 10000 | 1666 | 300 | 10.06 s | 10.6 s | 10.58 s | 91.9 MiB | 16.93 MiB | 1.49 s (1.19 MiB) | 7.98 s |

Budget from the spec (development targets): idle RSS <= 250 MiB, RSS during a sync <= 500 MiB. Both hold on this machine with large margin; on a Pi 4 the scan times will be longer (slower CPU and storage), which is why T5 must repeat it there.

## API latency, p50 / p95 in milliseconds (in process, no network)

| Call | 1000 entities | 3000 entities | 10000 entities |
|---|---|---|---|
| entity_list_50 | 3.2 / 3.5 | 5.0 / 5.4 | 10.7 / 11.4 |
| entity_list_filtered | 2.5 / 2.8 | 4.0 / 4.4 | 8.0 / 9.0 |
| device_list_50 | 2.4 / 2.7 | 2.6 / 2.9 | 3.5 / 3.8 |
| documents | 1.6 / 2.0 | 3.2 / 4.5 | 6.6 / 7.9 |
| search | 1.6 / 1.9 | 1.9 / 2.2 | 4.3 / 4.6 |
| changes | 2.0 / 2.2 | 2.0 / 2.4 | 2.0 / 2.2 |
| health_summary | 1.2 / 1.4 | 1.8 / 2.1 | 3.3 / 3.8 |
| overview | 5.0 / 5.5 | 6.1 / 6.3 | 7.1 / 8.4 |

Budget: p95 of a list call (50 results) below 750 ms after warm-up. Met on this machine; HTTP and Ingress overhead are not included.

## Short soak (3000 entities)

23 cycles of change, scan, list and search over 180 seconds. RSS 60.1 MiB at the start, 60.4 MiB at the end (samples: 60.2, 60.3, 60.3, 60.3). Database folder including the write-ahead log: 8.99 MiB at the end. No memory growth was visible. **This is not the 24 hour soak** the gate requires.

## What is not measured here

- Raspberry Pi 4 CPU, memory and SD card or SSD behaviour; the 24 hour soak; a nearly full disk on real hardware.
- WebSocket reconnect storms against a real Core (a burst of 60 events collapsing into one scan is covered by `tests/test_sprint_c.py`).
- Network latency to the Supervisor, Home Assistant's own load, and the browser rendering of very long lists.

## TestPi4, 4 GB: stage 0 and 1 of T5 (2026-11-19)

Real device, real (small) installation: 113 inventory objects, 20 documented objects. Measured with `ha apps stats` and `ha core stats` every 2 to 5 seconds. This is **not** a load test and says nothing about large installations or the 8 GB device. Stages 2 (synthetic load on the Pi CPU) and 3 (24 hour soak) have not been run and need their own go.

**Stage 0 (facts):** Raspberry Pi 4 Model B, HAOS 18.5, **SD card (mmc, 64 GB class)**, 46.7 GB free of 57.9 GB, load average 0.03 to 0.2, SoC about 42 C at idle.

| Moment | App memory | App CPU | Core memory |
|---|---|---|---|
| Idle, 20 minutes after a restart (3 samples) | 43.7 to 44.4 MiB | 0.11 to 0.12 % | 11.5 % |
| Idle, 150 s window (53 samples) | average 44.6 MiB, maximum 53.8 MiB | maximum 7.1 % (single samples) | 11.47 to 11.51 % |
| Event burst: three areas created within about 20 seconds | maximum 53.8 MiB | short peaks | unchanged (11.5 %) |
| Export "user content" (22 KiB, SHA-256 shown) | maximum 45.0 MiB | maximum 7.1 % | 11.51 % |

- **Debounce works on the device:** three registry changes created one scan (run 5, reason "after changes", 22:19), not three.
- The 5 to 7 % CPU samples repeat every 30 seconds: that is the background notification loop (it finds nothing to send while ntfy is off) caught by a sample; between them the app sits at 0.12 %. Memory in those samples rises by up to 10 MiB for a moment and returns at once. Worth a look if the 24 hour soak shows drift.
- Restore of an export was done earlier by the owner, but **not sampled** (the browser pane cannot pick a local file); the memory during restore is therefore not measured.
- Page load times in the browser were not measured; the pages appeared within a few seconds, including on the narrow (phone width) layout of the pane.

Budget check for what was measured: idle 44 MiB against 250 MiB, scan and export peak 54 MiB against 500 MiB, Core unchanged. Verdict for stage 0 and 1: **pass**; T5 as a whole stays **open** until stage 2 and 3 are done.

## TestPi4, 4 GB: stage 2 of T5, synthetic load on the Pi CPU (2026-11-19)

`python tests/perf/bench.py --sizes 1000 3000 10000 --soak-seconds 180`, run **inside the SSH app container** of the TestPi4 (Python 3.14.10, 4 cores, throwaway venv in `/tmp`), with the fake Core in a second process at low priority. Raw output: `testpi4/t5-bench-testpi4.json`.
**What this is:** the application code and SQLite on the Pi 4 CPU and SD card, with synthetic data. **What it is not:** the installed app under its AppArmor profile and container limits, and not a real Core. The run took about 13 minutes; load average stayed below 1.0, SoC temperature 42 to 46 C, Core memory 11.5 % throughout, the installed app stayed `started`.

| Entities | Devices | Automations | First scan | Repeat scan | Scan with 100 changes | Peak RSS | DB after first scan | Export | Validate | Restore build |
|---|---|---|---|---|---|---|---|---|---|---|
| 1000 | 166 | 100 | 4.52 s | 3.97 s | 4.04 s | 63.1 MiB | 2.14 MiB | 0.58 s (0.15 MiB) | 0.22 s | 3.04 s |
| 3000 | 500 | 300 | 11.43 s | 11.37 s | 11.52 s | 72.1 MiB | 6.03 MiB | 1.57 s (0.41 MiB) | 0.57 s | 7.02 s |
| 10000 | 1666 | 300 | 17.96 s | 19.26 s | 19.39 s | 96.8 MiB | 16.95 MiB | 4.45 s (1.19 MiB) | 1.62 s | 20.47 s |

API latency, p95 in milliseconds (in process, no network):

| Call | 1000 | 3000 | 10000 |
|---|---|---|---|
| entity_list_50 | 14.6 | 23.2 | 53.8 |
| entity_list_filtered | 10.9 | 18.2 | 38.9 |
| device_list_50 | 11.3 | 12.3 | 20.2 |
| documents | 8.1 | 18.2 | 37.7 |
| search | 7.3 | 8.8 | 21.1 |
| changes | 9.0 | 10.5 | 10.9 |
| health_summary | 6.0 | 10.1 | 16.9 |
| overview | 21.4 | 27.3 | 32.9 |

Soak inside the benchmark (180 s per size): RSS 59.4 to 60.4 MiB (1000), 65.7 to 65.9 MiB (3000), 82.0 to 82.8 MiB (10 000); database 3.5, 9.0 and 20.6 MiB at the end. At the larger sizes only 16 and 9 cycles fit into 180 s, so those two soaks have few samples; they are not a substitute for the 24 hour soak.

Against the budgets: peak RSS 97 MiB against 500 MiB (also in the largest case), list p95 54 ms against 750 ms. Compared with the development PC the Pi is about 1.5 to 2 times slower for scans and 2 to 5 times slower for API calls and the restore build. A scan of 10 000 entities takes about 18 to 19 s; the repeat scan is not faster than the first because every scan reads everything. Verdict for stage 2: **pass** for these budgets. T5 stays **open** until the 24 hour soak (stage 3) is done and the installed app has been measured under load.
