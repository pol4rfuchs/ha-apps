# Contract matrix

Generated from synthetic fixtures in `tests/fixtures/contract/`. Each fixture describes how a Home Assistant Core and Supervisor
behave (shapes, refused routes, broken answers). The table shows what this app does with them. It is not a record of a real installation.

## Capabilities per fixture

| Fixture | Onboarding | app_list | backup_list | host_info | config | device_registry | entity_registry | area_registry | floor_registry | label_registry |
|---|---|---|---|---|---|---|---|---|---|---|
| core_2026_7 | ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |
| core_2026_8 | ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |
| core_2026_9_plus | ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |
| malformed_response | partial_ready | supported | supported | supported | unavailable | supported | supported | supported | supported | supported |
| partial_ws | partial_ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |
| permission_403 | partial_ready | permission_denied | permission_denied | permission_denied | supported | supported | permission_denied | supported | supported | supported |
| supervisor_v1 | ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |
| supervisor_v2 | ready | unsupported | supported | supported | supported | supported | supported | supported | supported | supported |
| unknown_command | partial_ready | supported | supported | supported | supported | supported | supported | supported | unsupported | unsupported |
| unknown_fields | ready | supported | supported | supported | supported | supported | supported | supported | supported | supported |

## Collection outcome per domain

| Fixture | system | floor | area | label | device | entity | automation | script |
|---|---|---|---|---|---|---|---|---|
| core_2026_7 | completed | completed | completed | completed | completed | completed | completed | completed |
| core_2026_8 | completed | completed | completed | completed | completed | completed | completed | completed |
| core_2026_9_plus | completed | completed | completed | completed | completed | completed | completed | completed |
| malformed_response | completed | completed | schema_incompatible | completed | completed | completed | completed | completed |
| partial_ws | completed | completed | completed | unavailable | unavailable | unavailable | unavailable | unavailable |
| permission_403 | completed | completed | completed | completed | completed | permission_denied | permission_denied | permission_denied |
| supervisor_v1 | completed | completed | completed | completed | completed | completed | completed | completed |
| supervisor_v2 | completed | completed | completed | completed | completed | completed | completed | completed |
| unknown_command | completed | unsupported | completed | unsupported | completed | completed | completed | completed |
| unknown_fields | completed | completed | completed | completed | completed | completed | completed | completed |

## Stored objects per fixture

| Fixture | devices | entities | areas | floors | labels | excluded as sensitive |
|---|---|---|---|---|---|---|
| core_2026_7 | 3 | 4 | 1 | 1 | 1 | 2 |
| core_2026_8 | 3 | 4 | 1 | 1 | 1 | 2 |
| core_2026_9_plus | 3 | 4 | 1 | 1 | 1 | 2 |
| malformed_response | 3 | 4 | 0 | 1 | 1 | 2 |
| partial_ws | 0 | 0 | 1 | 1 | 0 | - |
| permission_403 | 3 | 0 | 1 | 1 | 1 | - |
| supervisor_v1 | 3 | 4 | 1 | 1 | 1 | 2 |
| supervisor_v2 | 3 | 4 | 1 | 1 | 1 | 2 |
| unknown_command | 3 | 4 | 1 | 0 | 0 | 2 |
| unknown_fields | 3 | 4 | 1 | 1 | 1 | 2 |

## What each fixture covers

- **core_2026_7** (Core 2026.7.4): Older device registry shape: config_entries list, via_device_id.
- **core_2026_8** (Core 2026.8.1): Sub entries and a primary config entry arrive; the old list is still sent.
- **core_2026_9_plus** (Core 2026.9.0): The old config_entries list is gone (announced removal); only sub entries and parent_device_id.
- **malformed_response** (Core 2026.9.0): Wrong shapes: the area registry answers an object, the REST config is not JSON, device rows contain junk.
- **partial_ws** (Core 2026.9.0): The WebSocket connection drops in the middle of the run, after the capability probe and three registries.
- **permission_403** (Core 2026.9.0): Default role: app list, backups, host and network refused; registries refused over WebSocket.
- **supervisor_v1** (Core 2026.7.4): Supervisor with the v1 API (the default): /addons answers 200, /apps is not a route (403).
- **supervisor_v2** (Core 2026.9.0): A future Supervisor without the v1 route: /addons answers 404, the app list is shown as unsupported.
- **unknown_command** (Core 2026.7.4): A Core that does not know the floor and label registry commands.
- **unknown_fields** (Core 2027.1.0): Every object carries fields this version has never seen. They must be ignored, never stored.

## Rules every fixture is checked against

- Only GET requests leave the app; the app list is read from `/addons` once, and a refusal is never answered with a guess on another route.
- Unknown fields, serial numbers, MAC addresses, identifiers and sensitive entities never reach stored objects, pages or the search index.
- A refused or broken source marks only its own domain; the others are kept and the state is `partial_ready`.
- A second identical scan records no change.
