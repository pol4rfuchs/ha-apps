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

## API (Sprint B, no UI yet)

All calls go through Ingress. Mutating calls need the header `X-Storybook-Request: 1`.

| Route | Purpose |
|---|---|
| `GET /api/v1/capabilities/report` | Capability matrix: supported, permission_denied, unsupported, unavailable |
| `GET /api/v1/onboarding` | Onboarding state |
| `POST /api/v1/onboarding/advance` | `{"privacy_ack": true}` runs probe, baseline snapshot and page generation (resumable) |
| `GET /api/v1/inventory?kind=device` | Stored objects (`device`, `entity`, `area`, `floor`, `label`) |
| `GET /api/v1/documents`, `GET /api/v1/documents/{id}` | Generated pages with your notes |
| `PATCH /api/v1/documents/{id}/notes` | Save your notes (optimistic locking with `etag`) |

## What is stored

Only allowlisted registry fields. Serial numbers, MAC addresses, identifiers and the Home Assistant location are not
stored. Entities of the domains person, device_tracker, camera, alarm_control_panel, lock and geo_location are
excluded and only counted. Names are scanned for tokens, passwords, IP and MAC addresses before they are saved.

## Status

Sprint B. See the README for what is not implemented yet.
