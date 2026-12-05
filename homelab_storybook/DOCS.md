# HomeLab Storybook

## Options

| Option | Description |
|---|---|
| `log_level` | Log verbosity of the app and the web server: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `ntfy_enabled` | Turns ntfy notifications on. Off by default. While off, the app sends nothing at all. |
| `ntfy_url` | HTTPS address of your own ntfy server (no path with credentials, no query). Plain `http` is refused. |
| `ntfy_topic` | Topic to publish to (letters, digits, `-`, `_`). |
| `ntfy_token` | Optional access token. It is never shown, stored in the database or written to logs. |

## Access

The UI is only reachable through Home Assistant Ingress (sidebar entry "Storybook", administrators only).
Port 8600 is internal and is not published on the host.

### External access

**Not recommended** to expose directly; **VPN only** if remote access is needed. The app has no login of its own and
relies on Home Assistant Ingress. Requests that do not come from the Ingress gateway or loopback are rejected.

## Permissions

`homeassistant_api` and `hassio_api` with `hassio_role: default` are requested. The Core proxy token carries admin
rights in Home Assistant, so the app limits itself: only allowlisted GET requests and read-only WebSocket commands
can be sent (`backend/storybook/security/allowlist.py`). Supervisor endpoints that need a higher role will report
`permission_denied`.

## Data and backup

All data lives in `/data/storybook.db` (SQLite, WAL). The app uses `backup: cold`: the Supervisor stops it
before copying `/data`, so the database is consistent. Before a schema migration the old database is copied
next to it as `storybook.db.bak-v<N>`.

## API

The UI uses these routes; all calls go through Ingress. Mutating calls need the header `X-Storybook-Request: 1`.

| Route | Purpose |
|---|---|
| `GET /api/v1/capabilities/report` | Capability matrix: supported, permission_denied, unsupported, unavailable |
| `GET /api/v1/onboarding` | Onboarding state |
| `POST /api/v1/onboarding/advance` | `{"privacy_ack": true}` runs probe, baseline snapshot and page generation (resumable) |
| `GET /api/v1/inventory?kind=device` | Stored objects (`device`, `entity`, `area`, `floor`, `label`) |
| `GET /api/v1/documents`, `GET /api/v1/documents/{id}` | Generated pages with your notes |
| `PATCH /api/v1/documents/{id}/notes` | Save your notes (optimistic locking with `etag`) |
| `POST /api/v1/collect` | Manual read-only rescan with change detection (once per 15 minutes, otherwise 429) |
| `GET /api/v1/changes?cls=&review_state=` | Change journal (types: added, removed, renamed, moved_area, integration_changed, version_changed, entity_disabled, relationship_changed, modified) |
| `PATCH /api/v1/changes/{id}/review` | `{"review_state": "confirmed"|"ignored", "comment": "..."}` |
| `GET /api/v1/snapshots` | Successful scan runs (points in time) |
| `GET /api/v1/diff?from_run=&to_run=` | Time travel between two runs; no history before the first scan exists |

## Rescans

The app subscribes to registry events (devices, entities, areas, floors, labels, core config). After 45 seconds
without further events it scans once, at most every five minutes. A full scan also runs every 24 hours. Reconnecting
never triggers a scan by itself, and an unchanged scan stores no new inventory versions. Every scan also checks
again which data sources the app may read. Entity state changes (`unavailable`) are not
tracked, so a flapping device is not a configuration change.

## Search

The search box finds devices, entities, automations, pages, notes, issues and projects. Words are matched as prefixes,
case and accents do not matter. Your input is never run as search syntax.

## Notifications (ntfy)

Optional and off by default. Turn it on in the app options, then choose in Settings which events may be sent
(scans keep failing, changes to review, information), the minimum importance, a daily limit, quiet hours (critical
messages still go out) and how long the same message is held back. Messages contain counts and fixed text only, never
names, addresses, notes or log lines. The server is fixed in the options; HTTPS is required, redirects are not followed,
and loopback, link-local and Home Assistant's internal network are refused. TLS errors are final (no downgrade).
Delivery is retried at most three times with a growing pause. "Send test message" sends one message after a
confirmation. External access note: the app never needs to be reachable from outside; only this outbound call exists.

## Export and restore

Backup and recovery has an export of this app's own data (a ZIP with JSONL files, a manifest and a SHA-256 per file).
The ZIP is **not encrypted**. Two profiles exist: everything including your own content (for backup), and inventory
only (for sharing, without notes, pages, issues, projects or review decisions). Only the first can be restored.

A restore replaces the whole app database. Steps: the file is checked without unpacking it (unsafe paths, size
bombs, checksums, newer data formats, bad rows), a dry run shows what will change, you type `RESTORE`, the current
database is saved to `/data/backups`, the new database is built aside and checked, and then swapped in atomically.
If anything fails, the previous state stays or is put back. While it runs, changes, scans and notifications pause.
Home Assistant and the Supervisor are never touched, and Home Assistant's own backup is separate: with `backup: cold`
the Supervisor stops this app while it copies `/data`.

## Resource guard

Settings shows free disk space, database size, memory and queued messages. Below 512 MiB free the app warns, below
256 MiB scans, exports and uploads are paused. Old outbox rows, audit rows, superseded versions and old export and
backup files are cleaned up automatically (at most three exports and three backups are kept).

## Automations and scripts

Automations and scripts come from the entity registry. Their references (entities, devices, areas, services) are only
extracted where Home Assistant lets the app read their configuration, which is the case for items created in the UI.
Items defined in YAML (packages, `automations.yaml` without UI) are listed without references and are never reported as
unaffected by an impact check. The raw configuration is never stored; templates are scanned, not executed.

## Documentation health

Discovery coverage and documentation quality are two separate numbers. Coverage counts supported sources among all
probed ones (denied sources stay in the count). Quality scores each documented object from 0 to 100 with fixed weights:
identity and source 25, fresh data 25, metadata 20, relationships 15 (only where they apply), your note 15 (or "needs no
note"). The overview always shows how many objects the quality number is based on.

## What is stored

Only allowlisted registry fields. Serial numbers, MAC addresses, identifiers and the Home Assistant location are not
stored. Entities of the domains person, device_tracker, camera, alarm_control_panel, lock and geo_location are
excluded and only counted. Names are scanned for tokens, passwords, IP and MAC addresses before they are saved.

## Status

Experimental. See the README for the current state and what is still open.
