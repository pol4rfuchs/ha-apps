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

## Status

Foundation build. See the README for what is not implemented yet.
