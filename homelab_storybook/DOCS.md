# HomeLab Storybook

## Options

| Option | Description |
|---|---|
| `log_level` | Log verbosity of the app and the web server: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |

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
`permission_denied` once the collectors exist.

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
never triggers a scan by itself, and an unchanged scan stores nothing. Entity state changes (`unavailable`) are not
tracked, so a flapping device is not a configuration change.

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

Sprint D. See the README for what is not implemented yet.
