# Navidrome security validation

Scope: preserve the existing 2.1.18 app contract, GHCR publication, options,
all mapped storage locations, backup exclusion, legacy migration and audio.
Inspired by the defense-in-depth approach of
[checkrayns/ha-navidrome](https://github.com/checkrayns/ha-navidrome).
The standalone fork's reduced feature set is deliberately not adopted.

## Controls and remaining risks

| Control | Candidate implementation | Remaining risk |
| --- | --- | --- |
| SEC-01 | Deny common HA credential paths in both profiles; no link clobbering | Other HA config files may contain secrets; writable media/share/config retained for custom data paths, podcasts and extra folders |
| SEC-02 | Mandatory AppArmor runtime child transition; restricted execution | Initialization retains broad execution; inherited base abstraction and interpreter/library mappings remain |
| SEC-03 | Runtime denies four capabilities; DAC access retained | Still root; non-root and dropping DAC capabilities need compatibility testing |
| SEC-04 | Native CI: enforce label, actual scan and transcode, restart, migration, synthetic policy probe | CI is not HAOS; test physical ALSA/Jukebox, supervisor stop and backups separately |
| SEC-05 | Pinned upstream manifest and tag/digest comparison | The digest is initially taken from the fork; registry comparison is required before promotion; existing security scans remain mandatory |
| SEC-06 | Optional master external-services switch, no new opt-in by default | Master switch defaults to upstream-compatible true; it is not an egress firewall |

Do not merge until native CI is green and the manually executed TestPi4 gates
are documented. No version bump here: Release Please handles versioning.

## TestPi4 release gates (not yet executed)

- [ ] Record existing app version, config, library counts, DB/cache paths,
  CPU/RAM, disk writes and backup size.
- [ ] Create and verify an independent HA backup with the database; preserve
  the older image/version. Do not test on the production Pi.
- [ ] Fresh install, normal update, stop/start and full restart: profile
  enforced, no unexpected denials, watchdog/healthcheck and logs correct.
- [ ] Default /media, SMB /share, NFS, additional folders including spaces,
  read-only external storage without link creation, writable existing folders.
- [ ] /data, /data/custom-db, app_config and existing custom DB paths;
  legacy migration, SQLite WAL, backup exclusions, plugins/cache.
- [ ] Admin, Subsonic, playlists, favorites, downloads, cover art,
  taglib and FFmpeg scan, MP3/Opus/AAC/OGG, optional external services,
  podcasts and Jukebox on the physical ALSA device.
- [ ] Confirm forbidden reads, writes and program execution using only
  synthetic fixtures. Check the actual kernel label and denial audit.
- [ ] Restore the backup in isolation and confirm library/admin/settings.
- [ ] Verify rollback with the original image, compare CPU/RAM/disk writes.
- [ ] Record CVE scan results and explicitly approve release.

Future separate candidate: opt-in strict read-only mounting (requires a
different migration/link strategy), non-root execution and controlled egress.
Do not toggle existing mounts to read-only while custom data and link creation
depend on them. Do not disable AppArmor to make a failing test pass.
