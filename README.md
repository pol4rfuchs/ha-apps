# Pol4rFuchs Home Assistant Apps

[![HA App Repository](https://img.shields.io/badge/HA%20App-Repository-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![HA App Wikis](https://img.shields.io/badge/WIKI-HA%20App%20Wikis-2ea44f?style=for-the-badge&logo=githubpages&logoColor=white)](https://pol4rfuchs.github.io/ha-apps/)
![aarch64](https://img.shields.io/badge/aarch64-supported-41BDF5?style=for-the-badge&logo=arm&logoColor=white)
![amd64](https://img.shields.io/badge/amd64-supported-41BDF5?style=for-the-badge&logo=amd&logoColor=white)

![Unsupported architectures](https://img.shields.io/badge/no%20support-armhf%20%7C%20armv7%20%7C%20i386-lightgrey?style=for-the-badge&logo=homeassistant&logoColor=white)
[![05 Release Please](https://github.com/pol4rfuchs/ha-apps/actions/workflows/05-release-please.yml/badge.svg?branch=main)](https://github.com/pol4rfuchs/ha-apps/actions/workflows/05-release-please.yml)

Custom Home Assistant apps (apps), prebuilt as multi-arch container images (`aarch64` + `amd64`).

![Visitors](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fpol4rfuchs%2Fha-apps%2Fstats%2Fvisitors.json&style=for-the-badge&logo=github&logoColor=white)
![Page views](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fpol4rfuchs%2Fha-apps%2Fstats%2Fviews.json&style=for-the-badge&logo=github&logoColor=white)
![Downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fpol4rfuchs%2Fha-apps%2Fstats%2Fdownloads.json&style=for-the-badge&logo=docker&logoColor=white)

> Repository totals over all apps, updated daily. *Visitors* is the sum of the daily unique visitors (GitHub keeps only 14 days, so the history is accumulated from the first run on). *Downloads* is the sum of the GHCR package downloads.

## Apps

> Production-oriented Home Assistant app catalog.

| App | Status | Runtime / Upstream | Category | Description |
|---|---|---|---|---|
| [TS6 Manager](ts6_manager/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `custom build` | Management | Web management interface for TeamSpeak 6 servers |
| [TeamSpeak 6 Server](teamspeak6/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `teamspeaksystems/teamspeak6-server` ![Docker Tag](https://img.shields.io/docker/v/teamspeaksystems/teamspeak6-server?style=flat-square&logo=docker&label=) | Voice | TeamSpeak 6 self-hosted voice server |
| [ntfy](ntfy/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `binwiederhier/ntfy` [![GitHub Release](https://img.shields.io/github/v/release/binwiederhier/ntfy?style=flat-square&logo=github&label=)](https://github.com/binwiederhier/ntfy/releases) | Notifications | Lightweight pub/sub push notification server |
| [ntfy Manager](ntfy_manager/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `custom build` | Management | Full-featured HAOS admin console for ntfy |
| [Navidrome](navidrome/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `deluan/navidrome` [![GitHub Release](https://img.shields.io/github/v/release/deluan/navidrome?style=flat-square&logo=github&label=)](https://github.com/deluan/navidrome/releases) | Media | Self-hosted music server with Subsonic API support |
| [Nextcloud](nextcloud/) | ![wip](https://img.shields.io/badge/-wip-FFA500?style=flat-square) | `nextcloud:X.X.X-apache` ![Docker Tag](https://img.shields.io/docker/v/_/nextcloud?style=flat-square&logo=docker&label=) | Storage | Self-hosted cloud platform for files, calendar, and collaboration |
| [Matrix Synapse](matrix_synapse/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `ghcr.io/element-hq/synapse` [![GitHub Release](https://img.shields.io/github/v/release/element-hq/synapse?style=flat-square&logo=github&label=)](https://github.com/element-hq/synapse/releases) | Messaging | Matrix homeserver for secure messaging |
| [Matrix Auth Service (MAS)](matrix_auth_service/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `ghcr.io/element-hq/matrix-authentication-service` [![GitHub Release](https://img.shields.io/github/v/release/element-hq/matrix-authentication-service?style=flat-square&logo=github&label=)](https://github.com/element-hq/matrix-authentication-service/releases) | Messaging | Next-gen OIDC/OAuth2 auth delegation for Matrix Synapse — required for Element X QR-code login |
| [Matrix Ketesa (Admin UI)](matrix_ketesa/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `custom build` [![GitHub Release](https://img.shields.io/github/v/release/etkecc/ketesa?style=flat-square&logo=github&label=)](https://github.com/etkecc/ketesa/releases) | Management | Admin web UI (Ketesa, formerly Synapse Admin) for Matrix Synapse, behind a login |
| [Matrix WhatsApp Bridge](matrix_whatsapp_bridge/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` [![GitHub Release](https://img.shields.io/github/v/release/mautrix/whatsapp?style=flat-square&logo=github&label=)](https://github.com/mautrix/whatsapp/releases) | Messaging | mautrix-whatsapp Application-Service bridge for Matrix Synapse |
| [Matrix Signal Bridge](matrix_signal_bridge/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` [![GitHub Release](https://img.shields.io/github/v/release/mautrix/signal?style=flat-square&logo=github&label=)](https://github.com/mautrix/signal/releases) | Messaging | mautrix-signal Application-Service bridge for Matrix Synapse |
| [Matrix Telegram Bridge](matrix_telegram_bridge/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` [![GitHub Release](https://img.shields.io/github/v/release/mautrix/telegram?style=flat-square&logo=github&label=)](https://github.com/mautrix/telegram/releases) | Messaging | mautrix-telegram Application-Service bridge for Matrix Synapse |
| [SearXNG](searxng/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `searxng/searxng` [![Last Commit](https://img.shields.io/github/last-commit/searxng/searxng?style=flat-square&logo=github&label=)](https://github.com/searxng/searxng/commits/master/) | Search | Privacy-respecting metasearch engine |
| [Nginx Proxy Manager](nginx_proxy_manager/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `jc21/nginx-proxy-manager` [![GitHub Release](https://img.shields.io/github/v/release/NginxProxyManager/nginx-proxy-manager?style=flat-square&logo=github&label=)](https://github.com/NginxProxyManager/nginx-proxy-manager/releases) | Proxy | Reverse proxy management UI with SSL support |
| [Intiface Central](intiface_central/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` | GUI | Intiface Central GUI application for device control |
| [Forgejo](forgejo/) | ![wip](https://img.shields.io/badge/-wip-FFA500?style=flat-square) | `forgejo/forgejo` [![Codeberg Release](https://img.shields.io/gitea/v/release/forgejo/forgejo?gitea_url=https%3A%2F%2Fcodeberg.org&style=flat-square&label=)](https://codeberg.org/forgejo/forgejo/releases) <!-- forge-check:allow: legitimate Forgejo upstream is hosted on Codeberg --> | Git | Self-hosted Git platform — free GitHub alternative with repos, issues, CI/CD and package registry |
| [Unbound](unbound/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` | DNS | Validating, recursive DNS resolver with DNSSEC support |
| [Restic Backup](restic_backup/) | ![wip](https://img.shields.io/badge/-wip-FFA500?style=flat-square) | `custom build` | Backup | Scheduled restic backups of HA config/media/app data with ntfy alerting on failure |
| [HomeLab Storybook](homelab_storybook/) | ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | `custom build` | Monitoring | Read-only automatic documentation, inventory and change journal for Home Assistant (foundation build) |
| [UniFi OS Control Center](unifi_os_control_center/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `custom build` | Network | Local-first UniFi OS monitoring and management for Home Assistant |
| [UniFi Toolkit](unifi_toolkit/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `Crosstalk-Solutions/unifi-toolkit` (Ingress wrapper, upstream unmodified) [![GitHub Release](https://img.shields.io/github/v/release/Crosstalk-Solutions/unifi-toolkit?style=flat-square&logo=github&label=)](https://github.com/Crosstalk-Solutions/unifi-toolkit/releases) | Network | UniFi dashboard with Wi-Fi Stalker, Threat Watch, Network Pulse and House Arrest; runs next to UniFi OS Control Center. MIT, upstream: [Crosstalk-Solutions/unifi-toolkit](https://github.com/Crosstalk-Solutions/unifi-toolkit) |
| [Vaultwarden](vaultwarden/) | ![wip](https://img.shields.io/badge/-wip-FFA500?style=flat-square) | `dani-garcia/vaultwarden` [![GitHub Release](https://img.shields.io/github/v/release/dani-garcia/vaultwarden?style=flat-square&logo=github&label=)](https://github.com/dani-garcia/vaultwarden/releases) | Security | Lightweight Bitwarden-compatible password manager server (needs HTTPS reverse proxy) |
| [CortenDesk](cortendesk/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `ghcr.io/marcpope/cortendesk` (thin wrapper, no upstream changes) [![GitHub Release](https://img.shields.io/github/v/release/marcpope/cortendesk?style=flat-square&logo=github&label=)](https://github.com/marcpope/cortendesk/releases) | Remote Access / Management | RustDesk console with embedded ID and relay server (hbbs/hbbr): device list, groups, users with permissions, shared address books, audit log and optional web client; stock RustDesk clients use it as "API Server". Unofficial community app, not endorsed or supported by the upstream author. AGPL-3.0, upstream: [marcpope/cortendesk](https://github.com/marcpope/cortendesk), [marcpope/cortendesk-server](https://github.com/marcpope/cortendesk-server) |
| [Linkwarden](linkwarden/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `ghcr.io/linkwarden/linkwarden` [![GitHub Release](https://img.shields.io/github/v/release/linkwarden/linkwarden?style=flat-square&logo=github&label=)](https://github.com/linkwarden/linkwarden/releases) | Bookmarks / Archive | Bookmark manager that keeps a PDF, screenshot, web page copy and readable view of every saved page, with built-in PostgreSQL and an optional remote browser; AGPL-3.0 |
| [NetBox](netbox/) | ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | `ghcr.io/netbox-community/netbox` [![GitHub Release](https://img.shields.io/github/v/release/netbox-community/netbox?style=flat-square&logo=github&label=)](https://github.com/netbox-community/netbox/releases) | Network / Documentation | IPAM and DCIM for your network with built-in PostgreSQL and Valkey; Apache-2.0 |

## Pipeline

> Planned apps currently in the pipeline — not yet released.

| App | Status | Runtime / Upstream | Category | Description |
|---|---|---|---|---|
| Technitium DNS Server | ![planned](https://img.shields.io/badge/-planned-6C757D?style=flat-square) | `custom build` | DNS | Self-hosted DNS server with DoH/DoT/DoQ, local zones, and ad-blocking (host network) |
| LPI | ![planned](https://img.shields.io/badge/-planned-6C757D?style=flat-square) | `custom build` | Privacy | Live Privacy Inspector — scans and reports privacy-sensitive exposure across the stack |
| Arcane | ![planned](https://img.shields.io/badge/-planned-6C757D?style=flat-square) | `ghcr.io/getarcaneapp/manager` | Docker Management | Docker management UI (containers, Compose projects, images, updates, vulnerability scans) for the Home Assistant host. **On hold:** Arcane cannot run under a sub-path, which Home Assistant Ingress requires. The upstream feature request ([#576](https://github.com/getarcaneapp/arcane/issues/576)) is closed, but v2.15.1 has no base-path setting and setting `APP_URL` to a sub-path is reported to end in a redirect loop. A workaround exists (nginx in front plus a script that rewrites all URLs in the browser), but any Arcane update can break it, so this app waits for upstream support. Unofficial community app, not endorsed or supported by the upstream authors. BSD-3-Clause — upstream: [getarcaneapp/arcane](https://github.com/getarcaneapp/arcane) |

### Status

| Badge | Meaning |
|---|---|
| ![stable](https://img.shields.io/badge/-stable-2ea44f?style=flat-square) | Production-ready and actively used |
| ![ready](https://img.shields.io/badge/-ready-41BDF5?style=flat-square) | Functional, but not yet production-validated |
| ![experimental](https://img.shields.io/badge/-experimental-9B59B6?style=flat-square) | Experimental implementation — expect breaking changes and incomplete functionality |
| ![wip](https://img.shields.io/badge/-wip-FFA500?style=flat-square) | Work in progress — not yet validated on HAOS |
| ![planned](https://img.shields.io/badge/-planned-6C757D?style=flat-square) | Planned — in pipeline, not yet started or in early scaffolding |
| ![deprecated](https://img.shields.io/badge/-deprecated-D73A49?style=flat-square) | Deprecated — no longer recommended and may be removed in a future release |

## Installation

[![Add Repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fpol4rfuchs%2Fha-apps)


1. Open Home Assistant
2. Navigate to **Settings → Apps → App Store → ⋮ → Repositories**
3. Add this URL:
   ```
   https://github.com/pol4rfuchs/ha-apps
   ```
4. Reload the store — all available apps appear automatically

## Architecture

All apps are built for:

- `aarch64` (Raspberry Pi 4, etc.)
- `amd64` (x86-64 systems)

No `armhf`, `armv7`, or `i386` builds.

## Prebuilt Images

Apps are distributed as prebuilt multi-arch container images via the GitHub Container Registry (GHCR).
Home Assistant pulls the finished image — no local build required on your device.

```
GitHub (source + CI)   → builds via GitHub Actions runners
GHCR (ghcr.io)         ← images live here
```

## Security

Found a vulnerability in the packaging of an app? Please report it privately, see [SECURITY.md](SECURITY.md).

## License

Each app may have its own license terms — see the respective app folder.
