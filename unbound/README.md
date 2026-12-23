<div align="center">

<img src="https://raw.githubusercontent.com/pol4rfuchs/ha-apps/main/unbound/logo.png" alt="Unbound DNS Resolver Logo" width="500">

# 🛡️ Unbound DNS Resolver — Home Assistant App

</div>

<div align="center">

[![GitHub Repo](https://img.shields.io/badge/GitHub-ha--apps-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![Unbound Version](https://img.shields.io/badge/Unbound-1.26.3-2C3E50?style=for-the-badge&logoColor=white)](https://nlnetlabs.nl/projects/unbound/about/)
[![Home Assistant App](https://img.shields.io/badge/Home%20Assistant-App-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/addons/)

**A self-managed Home Assistant app providing a recursive DNS resolver using [Unbound](https://nlnetlabs.nl/projects/unbound/about/). Fully configured through the built-in web UI — no YAML editing required.**

</div>

---

## 🧭 Overview

| Property | Value |
|---|---|
| **Upstream** | `nlnetlabs/unbound` |
| **Unbound version** | `1.26.3` |
| **App version** | `1.26.3-ha4-pol4r1` |
| **Default port** | `5053` (mapped from container `53`) |
| **Config** | Web UI (no YAML editing) |
| **Arch** | `amd64`, `aarch64` |

---

## Features

### Web UI Dashboard
- Hero cards: total queries, cache hit rate, blocked domains
- Server info bar: uptime, threads, avg recursion, prefetches, unwanted queries
- A donut chart for query types (A, AAAA, MX, etc.) and bars for response codes (NOERROR, NXDOMAIN, etc.)
- Memory usage (non-zero entries only)
- Dark mode

### DNS Management
- **Blocklists**: Add/remove blocklist URLs, one-click refresh & apply, automatic daily refresh. Formats: hosts files, one domain per line, wildcard lines (`*.domain`), Adblock/AdGuard domain rules (`||domain^`). Blocked domains and their subdomains resolve to `0.0.0.0` / `::`; if a download fails, the last good copy stays in use
- **Whitelist**: Exclude domains from blocklists, including subdomains of a blocked domain
- **Local DNS Records**: Custom hostname-to-IP mappings with instant apply
- **Export & Import**: all web UI settings as one JSON file (Advanced tab), named with date and time
- **Two DoT providers**: one button fills in Quad9 and Cloudflare (strict DNS-over-TLS, with a confirmation first)
- **Cache kept on save**: Save & Apply keeps the DNS cache when the change allows it
- **Cache Controls**: Flush individual domains or entire cache
- **Query Log**: Recent queries viewer, top domains chart, filter by domain/client

### Server Settings (all hot-reloaded, no restart needed)
- **Network**: Access control, forward servers (`IP[@port][#tls-name]`), DNS-over-TLS to the upstream (strict, or with fallback to recursion), IPv4/IPv6, optional IPv6 listener
- **Performance**: Thread count, prefetch, fast server selection, EDNS buffer size, minimal responses
- **Cache**: Message/RRset/negative cache sizing, min/max TTL, negative TTL, serve expired, aggressive NSEC
- **Security & Privacy**: DNSSEC, QNAME minimisation, identity/version hiding, CAPS for ID (0x20), DNS rebinding protection, refuse `ANY`, per-zone and per-client rate limits, harden-large-queries / harden-short-bufsize, unwanted-reply threshold
- **Logging** (on the Advanced page): Verbosity, query logging

### Under the Hood
- Recursive resolver or forwarding mode (including DNS-over-TLS)
- DNSSEC validation
- Docker health check (DNS query monitoring)
- Root hints auto-update on startup
- Config validation with automatic rollback on failure
- Custom `unbound.conf` support for advanced users

## Installation

1. Add this repository to your Home Assistant app store:

   [![Add repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https://github.com/pol4rfuchs/ha-apps)

   Or manually: **Settings** > **Apps** > **App Store** > **⋮** > **Repositories** > Add `https://github.com/pol4rfuchs/ha-apps`

2. Find "Unbound" in the app store and click **Install**
3. Start the app and open the **Web UI** to configure everything

## Configuration

Settings are organized across dedicated tabs (Network, Performance, Cache, Security, Advanced). Changes are applied immediately via hot-reload — no app restart needed (except for thread count changes).

The only option in the HA app panel is `log_level`. It sets the log detail of the start-up script, the web UI and Unbound itself (Unbound `verbosity` 0, 1, 2 or 4); see DOCS.

### Custom Configuration

For advanced users who need full control over `unbound.conf`:

1. Enable **Custom Config** in the web UI Advanced page
2. Place your `unbound.conf` at the app config path shown in the app log (e.g. `/addon_configs/<slug>_unbound/unbound.conf`)
3. Restart the app

When custom config mode is enabled, all other settings are ignored. Keep a `remote-control:`
section in your file, otherwise the statistics, cache flush and reload in the web UI do not work.

### Overlay Files (mix GUI + snippets)

If you want most settings from the GUI but need a few extras unbound supports (e.g. `local-zone "x." nodefault` to free up reserved zones, `auth-zone:`, `view:`), drop one or both of these files into the app config folder. Overlays are active whenever **Use custom unbound.conf** is **off**.

- `/addon_configs/<slug>_unbound/unbound-overlay.conf` — lines are injected at the **end** of the generated `server:` block. Use this for extra `server:` directives. **Do not** wrap the contents in a `server:` header.

  ```
  local-zone: "yourdomain.lan." nodefault
  local-zone: "168.192.in-addr.arpa." nodefault
  private-address: 10.0.0.0/8
  ```

- `/addon_configs/<slug>_unbound/unbound-extra.conf` — appended **after** the `server:` block. Use this for whole top-level sections.

  ```
  auth-zone:
      name: "lan."
      zonefile: "/config/lan.zone"

  view:
      name: "guest"
      local-zone: "internal.lan." refuse
  ```

Precedence: because unbound keeps the last occurrence of a scalar directive within `server:`, anything in `unbound-overlay.conf` overrides the corresponding GUI value. List-type directives (`local-zone`, `access-control`, …) stack.

If the combined config fails `unbound-checkconf`, the app falls back to GUI-only and shows a banner in the **Advanced** tab with the validation error so you can fix the snippet without losing DNS.

### First Run

On first startup, the app creates a default configuration. After that, all settings live in `/data/config.json` and are managed exclusively through the web UI.

## Network Configuration

The app listens on port **5053** by default (mapped from container port 53). DHCP cannot hand out
a port, so clients cannot use `5053` directly. Typical setups:

- Put a forwarding resolver in front, for example AdGuard Home, and set its upstream DNS server
  to `<ha-host>:5053`. Point your router's DHCP at AdGuard Home.
- Or change the port mapping to 53 in the app's **Network** settings if nothing else on the host
  uses it, then point DHCP at the Home Assistant host.

Never forward port 5053 (or 53) from the internet, see "Local and external access" in `DOCS.md`.

## Troubleshooting

### Test DNS Resolution

```bash
dig @<homeassistant-ip> -p 5053 google.com
```

### Check App Logs

View logs in Home Assistant: **Settings** > **Apps** > **Unbound** > **Log**

## License

MIT License. This app is a hardened fork of [fenio/ha-addons](https://github.com/fenio/ha-addons), which is MIT-licensed.

Unbound itself (NLnet Labs) is licensed under the BSD 3-Clause License, see [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).
