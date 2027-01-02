# Navidrome — Home Assistant App

Self-hosted music server with Subsonic/Airsonic API. Works with DSub, Symfonium, Ultrasonic, Feishin and any other Subsonic-compatible client.

---

## Quick Start

1. **Settings → Apps → App Store → ⋮ → Repositories**
2. Add: `https://github.com/pol4rfuchs/ha-apps`
3. Install **Navidrome** and set at minimum:

```yaml
ND_MUSICFOLDER: "/media/music"
```

4. Click **Start** and open the Web UI on port `4533`
5. On first start, create your admin account in the browser

---

## Music Folder Paths

| Source | Path |
|--------|------|
| USB / HDD via HA | `/media/...` |
| SMB share (Samba app) | `/share/...` |

---

## Configuration

All options map 1:1 to [Navidrome environment variables](https://www.navidrome.org/docs/usage/configuration-options/).

Key options:

| Option | Default | Description |
|--------|---------|-------------|
| `ND_MUSICFOLDER` | `/media/music` | **Required.** Path to your music library. |
| `ND_DATAFOLDER` | `/data` | Database location. The cache is not affected: it is always `/data/cache`. **Keep it under `/data`** (always persistent; part of the backup as long as neither the data folder nor a folder above it below `/data` ends like a backup exclude pattern, see "Backup and cache"). The mounts `/config` (the app's own configuration folder `app_config`, `/addon_configs/<slug>/` on the host), `/media`, `/share` and `/homeassistant` are persistent too but not part of the `/data` backup. Data is lost on restart only in paths that lie in the container's own file system, that is outside `/data` and these mounts. The former default `/config/addons_config/navidrome` is a subfolder of `/config`; its old data is migrated automatically at start, but only if a database lies there, `ND_DATAFOLDER` points somewhere else and no database exists at the new location yet. |
| `ND_SCANNER_SCHEDULE` | `@every 24h` | When the library is scanned automatically. Allowed: an interval such as `@every 24h` or `@every 1h30m`, the descriptors `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`, or a cron expression with 5 or 6 fields (for example `0 3 * * *` = every day at 03:00). `0` switches the automatic scan off (checked with Navidrome 0.64.2: no periodic scan is scheduled). An invalid value would make Navidrome stop at start, so the app replaces it with `@every 24h` and writes a warning to its log; the check is coarse and does not test the value ranges inside a cron field. |
| `log_level` | `info` | `trace / debug / info / warning / error`. Sets Navidrome's `ND_LOGLEVEL` (`warning` → `warn`) and the app's own log output. Replaces the former `ND_LOGLEVEL` option. |
| `ND_EXTRA_MUSIC_FOLDERS` | — | Comma-separated extra music folders (e.g. `/share/music2,/media/usb/music`). Each existing folder is linked into `ND_MUSICFOLDER` at start. |
| `ND_JUKEBOX_ENABLED` | `false` | Play audio on server hardware (requires sound device). |

The app runs Navidrome as **root**; there is no `PUID`/`PGID` option. Last.fm API key/secret, Spotify credentials, external authentication and jukebox devices cannot be configured through the app options.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Web UI not loading | Check port `4533` is mapped in the Network tab |
| Music not showing | Verify `ND_MUSICFOLDER` path is correct and readable |
| Scan not running | Trigger manually: UI → Settings → Scan Library. Also check `ND_SCANNER_SCHEDULE`: `0` means no automatic scan, and an invalid value is replaced by `@every 24h` (see the app log). |
| Track number empty for WAV files | Navidrome reads the track number of a WAV file from the RIFF INFO tag `IPRT`, not from `ITRK` (tested with Navidrome 0.64.2: `IPRT=7` shows track 7, `ITRK=4` shows none). WAV tags are limited in general; for albums prefer FLAC or MP3, where the track number (FLAC `TRACKNUMBER`, ID3 `TRCK`, also `1/3`) arrives normally. |
| Client can't connect | Use Subsonic API URL: `http://[HA-IP]:4533` |
| Admin user / library gone after restart (pre-v2.1.3) | `ND_DATAFOLDER` pointed to a non-persistent path. Update the app, then check the log for an automatic migration message. If your data was already lost, recreate the admin user once. |

## Backup and cache

The app always keeps its cache in `/data/cache`, independent of `ND_DATAFOLDER`. Home Assistant backups of this app contain `/data` with the database (`navidrome.db`, `-wal`, `-shm`), but only while two conditions hold: the data folder lies in `/data` (a data folder outside `/data`, for example in `app_config`, is not part of this statement), and neither the data folder nor any folder above it (below `/data`) has a path that ends like one of the patterns below, for example `/data/cache/images/aa/bb/db` is affected because its parent `/data/cache/images/aa/bb` matches (the app refuses to start otherwise). The regenerable cache files are not backed up. The paths below are relative to `/data` and name exactly what is left out:

- `cache/images/??/??` (cover art cache; `??` means any two characters, in practice Navidrome's two-character hash folders `<xx>/<xx>`)
- `cache/transcoding/??/??` (transcoding cache, same layout)

Everything else stays in the backup: the empty first-level hash folders (`cache/images/<xx>/`, `cache/transcoding/<xx>/`), every file whose path neither ends like a pattern nor lies below a folder that does (for example a file directly in `cache/images` or `cache/transcoding`; a file `cache/images/aa/zz` does match and is left out), the marker files `cache/images/.nd-migrated` and `cache/transcoding/.nd-migrated`, `cache/backgrounds` and everything in `cache/plugins` (compiled plugin code and your own plugins, for example a file `wazero-demo.ndp`). An entry whose path ends like a pattern is missing completely, and so is everything below it (for example `cache/images/aa/bb/cover.jpg`). After a restore Navidrome rebuilds the caches on demand, so the first cover and transcoded requests are a little slower. The music files are not part of the backup either; they live in your media or share folder.

**The Supervisor matches these patterns at the end of every path, not at `/data`.** A folder that ends like a pattern is left out of the backup with all its files, wherever it is (also an old cache below a custom data folder, for example `/data/music-db/cache/images/ab/cd/`, which is fine because that is only a cache). That would take the database with it if the data folder, or any folder above it below `/data`, ended like a pattern. So, if the data folder lies in `/data`, the app **refuses to start** in that case: it logs a `FATAL` message naming the folder and the pattern and exits; nothing is changed or deleted. Examples that are refused: `/data/cache/images/aa/bb`, `/data/xyz/cache/images/aa/bb`, `/data/cache/transcoding/ab/cd`, and any folder below them (a parent that ends like a pattern is enough). Use `/data` (the default) or another folder below `/data` such as `/data/music-db`. The check only applies to data folders under `/data` (a data folder elsewhere is not part of the `/data` backup) and only looks at the folder path, it does not follow symlinks.

**Limitation:** the database is only part of the backup while the data folder does not end like one of these patterns. This also applies if only a parent folder matches: for the data folder `/data/cache/images/aa/bb/db` the parent `bb` ends like `cache/images/??/??`, so the whole subtree is left out of the backup and the app refuses to start. If you already have a database in such a folder or below one (for example from an earlier setup), the app does not start until you change `ND_DATAFOLDER`: stop the app, move `navidrome.db`, `navidrome.db-wal` and `navidrome.db-shm` to the new folder (for example `/data`), set `ND_DATAFOLDER` to it and start again. The app does not move or delete anything itself.

A data folder in the cache folder whose path does not end like a pattern, for example `/data/cache` or `/data/cache/images`, is not refused and starts, but the database then sits next to the caches, so the app logs a warning. Use `/data` instead. A path that ends like a pattern, for example `/data/cache/images/aa/bb`, is refused (see above). A data folder that contains a newline (also at the end) or another control character is always refused, wherever it lies.

**Update note:** before this change Navidrome put its cache in `<ND_DATAFOLDER>/cache`. With the default `/data` nothing changes. With another data folder, for example `/data/music-db`, the old cache stays on disk, is no longer used and is not touched; the app logs a hint, and you can delete the regenerable folders `<ND_DATAFOLDER>/cache/images` and `<ND_DATAFOLDER>/cache/transcoding` by hand. Do not delete anything else in the old cache folder, for example `plugins`. Navidrome fills the new cache in `/data/cache` on demand.

## Local and external access

**Local (LAN):** open `http://<ha-host>:4533`; Subsonic clients use the same URL. Access is protected by Navidrome's own login. There is no `ssl` option, so use a reverse proxy if you need HTTPS.

**Access scope:** use port `4533` only in your LAN or over a VPN. The app has no Ingress, so this port is the only way in.

**External (internet):** recommendation **ok, but only through a reverse proxy with TLS.** Never forward port `4533` directly. Public share links stay off (`ND_ENABLESHARING: false` by default), and the outgoing services (Last.fm, ListenBrainz, insights collector, Gravatar) are all off by default; keep them opt-in.

## Security hardening

The AppArmor profile separates the Home Assistant initialization shell from the
long-running Navidrome process. The latter transitions into a dedicated child
profile, where FFmpeg, FFprobe and MPV are allowed for transcoding, scanning and
Jukebox. The built-in external scanner can re-execute Navidrome itself, without
leaving the child profile. General-purpose shells, curl, wget, SQLite CLI and direct execution of
the musl loader are explicitly denied. The runtime cannot use chown, fowner,
fsetid or kill capabilities. DAC capabilities remain available for existing
libraries and database files with non-default ownership.

Core credential paths `/homeassistant/secrets.yaml`, `/homeassistant/.storage`
and `/homeassistant/.ssh` are denied in both profiles. The runtime cannot read
the Supervisor options JSON or the initialization environment file, and the
wrapper removes Supervisor token variables before launching Navidrome. This is
defense in depth, not a complete isolation boundary: other HA files can contain
credentials, the existing writable mount points remain available for flexible
data paths and library functionality, and the server still runs as root.

- `ND_ENABLEEXTERNALSERVICES` is a master privacy switch (default true for
  backwards-compatible metadata behavior). Set it to false to disable the
  upstream external service integrations. Existing individual Last.fm,
  ListenBrainz, Gravatar and insight settings remain off by default. This is
  not a network firewall; plugins and other outbound requests may still work.
- Extra folder symlinks no longer overwrite existing paths; spaces inside
  folder names are preserved. Existing symlinks are left untouched.
- The upstream multi-architecture image digest is pinned. Update the version
  and digest together; the dedicated native CI workflow verifies the pair
  against the upstream registry. The normal GHCR publication and Release
  Please process are unchanged.

Before promoting a hardening change, verify the enforced profile, actual audio
hardware, all configured data locations, migration, backup/restore and rollback
on a non-production HAOS installation. See [security validation](SECURITY-VALIDATION.md).
