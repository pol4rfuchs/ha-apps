<div align="center">

<img src="https://raw.githubusercontent.com/pol4rfuchs/ha-apps/main/navidrome/logo.png" alt="Navidrome Logo" width="500">

# 🎵 Navidrome — Home Assistant App

</div>

<div align="center">

[![GitHub Repo](https://img.shields.io/badge/GitHub-ha--apps-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![Navidrome Version](https://img.shields.io/badge/Navidrome-0.65.0-0B7FFF?style=for-the-badge&logo=navidrome&logoColor=white)](https://github.com/navidrome/navidrome)
[![Home Assistant App](https://img.shields.io/badge/Home%20Assistant-App-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/addons/)

**Self-hosted music server and streamer — Subsonic/Airsonic API compatible, works with any Subsonic client.**

</div>

---

## 🧭 Overview

| Property | Value |
|---|---|
| **Upstream image** | `deluan/navidrome` |
| **Default port** | `4533` |
| **Arch** | `amd64`, `aarch64` |
| **API** | Subsonic / Airsonic compatible |
| **Clients** | DSub, Symfonium, Ultrasonic, Feishin, … |

---

## 🚀 Installation

### Step 1 — Add the repository

```text
Settings → Apps → App Store → ⋮ → Repositories
```

Add:

```text
https://github.com/pol4rfuchs/ha-apps
```

### Step 2 — Install & configure

Install **Navidrome** and set at minimum:

```yaml
ND_MUSICFOLDER: "/media/music"
```

### Step 3 — Start

Open the Web UI via the button in the app Info tab (port `4533`).  
On first start, create your admin account.

---

## ⚙️ Configuration

All options map 1:1 to [Navidrome environment variables](https://www.navidrome.org/docs/usage/configuration-options/).

| Option | Default | Description |
|---|---|---|
| `ND_MUSICFOLDER` | `/media/music` | **Required.** Path to your music library. |
| `ND_DATAFOLDER` | `/data` | Database location. The cache is always `/data/cache`, independent of this option. |
| `ND_SCANNER_SCHEDULE` | `@every 24h` | Cron or duration. `0` = disabled. |
| `log_level` | `info` | `trace / debug / info / warning / error`. Sets Navidrome's `ND_LOGLEVEL` (`warning` → `warn`) and the app's own log output. Replaces the former `ND_LOGLEVEL` option. |
| `ND_ENABLEDOWNLOADS` | `true` | Allow downloading tracks from the UI. |
| `ND_EXTRA_MUSIC_FOLDERS` | — | Comma-separated extra music folders; each is linked into `ND_MUSICFOLDER`. |
| `ND_JUKEBOX_ENABLED` | `false` | Play audio on server hardware. Needs jukebox devices, which are not configurable here. |
| `ND_LASTFM_ENABLED` | `false` | Last.fm scrobbling and metadata. The API key and secret cannot be set here, see below. |
| `ND_LISTENBRAINZ_ENABLED` | `false` | ListenBrainz scrobbling. |

Only the options listed in the app configuration exist; the Supervisor rejects anything else. Not available as options: Last.fm API key and secret, Spotify credentials, external authentication (reverse-proxy SSO header) and jukebox devices.

The app runs Navidrome as root. There is no `PUID`/`PGID` setting; files that Navidrome writes into your music folder belong to root.

Full option reference: <https://www.navidrome.org/docs/usage/configuration-options/>

---

## 🌐 Ports

| Port | Protocol | Purpose |
|---|---|---|
| `4533` | TCP | Navidrome Web UI + Subsonic API |

---

## 📂 Music folder paths

| Source | Typical path |
|---|---|
| USB / HDD via HA | `/media/...` |
| SMB share (Samba app) | `/share/...` |
| NFS mount | `/share/...` |

---

## 💾 Data persistence

```text
/data/
├── navidrome.db      ← Library database
└── cache/            ← Fixed cache folder (cover art, transcoding, compiled plugin code)
```

HA backups include the app `/data` directory automatically, with the database as long as the data folder lies in `/data` and neither it nor any folder above it (below `/data`) ends like one of the patterns below (so `/data/cache/images/aa/bb/db` is affected as well). The only things left out are files and folders whose path ends like `cache/images/<xx>/<xx>` or `cache/transcoding/<xx>/<xx>` (in the cache folder `/data/cache`, and also deeper in the tree, because the match is made at the end of the path) with all their cached files; an entry whose path ends like a pattern is missing completely, and so is everything below it (for example `cache/images/aa/bb/cover.jpg`). What stays: the empty first-level hash folders `<xx>/`, every file whose path neither ends like a pattern nor lies below a folder that does (for example directly in `cache/images`; `cache/images/aa/zz` does match and is left out), the marker files `.nd-migrated`, and everything else below `cache/` such as `cache/plugins`. The caches are rebuilt on demand after a restore, so the first cover and transcoded requests are a little slower.

The Supervisor matches these patterns at the end of a path, so the app refuses to start (log message `FATAL`, data untouched) if `ND_DATAFOLDER`, or a folder above it, ends like one of them, for example `/data/cache/images/aa/bb` or `/data/cache/transcoding/ab/cd`. A data folder under `/data` that collides with a pattern blocks the start; a data folder outside `/data` is not refused by this check, but it is not part of the `/data` backup at all (and the app warns that it may not be persistent).

---

## 🔧 Troubleshooting

| Problem | Fix |
|---|---|
| Web UI not loading | Check that port `4533` is mapped in the Network tab |
| Music not showing | Verify `ND_MUSICFOLDER` path is correct and readable |
| Scan not running | Trigger manually: UI → Settings → Scan Library |
| Client can't connect | Use the Subsonic API URL: `http://[HA-IP]:4533` |

---

## 📜 License

The Home Assistant app wrapper, metadata, Dockerfile, scripts,
workflows and documentation in this directory are licensed under the
Apache License 2.0.

The upstream Navidrome project is not relicensed by this repository
and remains under its upstream license.

Upstream:

- Navidrome: https://github.com/navidrome/navidrome
- Upstream license: GPL-3.0, see upstream repository

Third-party trademarks, logos, names and assets remain the property of
their respective owners.

See also:

- [`../LICENSE`](../LICENSE)
- [`../NOTICE`](../NOTICE)
- [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)