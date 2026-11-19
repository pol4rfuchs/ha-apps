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
