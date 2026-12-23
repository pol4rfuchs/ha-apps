<div align="center">

<img src="https://raw.githubusercontent.com/pol4rfuchs/ha-apps/main/nginx_proxy_manager/logo.png" alt="Nginx Proxy Manager Logo" width="500">

# 🔀 Nginx Proxy Manager — Home Assistant App

</div>

<div align="center">

[![GitHub Repo](https://img.shields.io/badge/GitHub-ha--apps-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![NPM Version](https://img.shields.io/badge/NPM-2.17.1-E74C3C?style=for-the-badge&logo=nginx&logoColor=white)](https://github.com/NginxProxyManager/nginx-proxy-manager)
[![Home Assistant App](https://img.shields.io/badge/Home%20Assistant-App-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/addons/)

**Reverse proxy management with a clean UI, SSL automation and native Home Assistant integration.**

</div>

---

## 🧭 Overview

| Property | Value |
|---|---|
| **Upstream image** | `jc21/nginx-proxy-manager` |
| **NPM version** | 2.17.1 |
| **Admin UI port** | `81` |
| **HTTP port** | `80` |
| **HTTPS port** | `443` |
| **Arch** | `amd64`, `aarch64` |
| **Database** | SQLite (default) or MariaDB app |

---

## ✨ Features

- Official `jc21/nginx-proxy-manager` image — upstream updates apply directly
- SQLite (default) or MariaDB app integration
- Web UI on port `81`
- Dark mode (native NPM UI)
- AppArmor profile included (`apparmor: true`), limited to the paths the app needs
- HA backup compatible — data and certificates included in snapshots
- Let's Encrypt with DNS-01 / Cloudflare / wildcard support
- Multi-arch: `amd64` + `aarch64`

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

Install **Nginx Proxy Manager** and open the Configuration tab.

Minimal config (SQLite):

```yaml
# No required options for SQLite — just start
```

With MariaDB:

```yaml
db_type: mariadb
mariadb_host: "core-mariadb"
mariadb_port: 3306
mariadb_name: "npm"
mariadb_user: "npm"
mariadb_password: "your-password"
```

### Step 3 — Start

Open the Web UI at `http://[HA-IP]:81`.

On first start NPM shows a setup wizard ("Welcome! Get started by creating your admin account."). Create the admin account right away: until you do, anyone on your LAN who can reach port 81 can create it. There is no default login (`admin@example.com` / `changeme`) since NPM 2.13.

---

## ⚙️ Configuration

| Option | Default | Description |
|---|---|---|
| `db_type` | `sqlite` | `sqlite` or `mariadb`. |
| `mariadb_host` | `""` | MariaDB hostname (HA app: `core-mariadb`). Required with `db_type: mariadb`, the app does not start without it. |
| `mariadb_port` | `3306` | MariaDB port. |
| `mariadb_name` | `npm` | Database name. |
| `mariadb_user` | `npm` | MariaDB username. |
| `mariadb_password` | `""` | MariaDB password. |
| `disable_ipv6` | `false` | Disable IPv6 in nginx. |
| `log_level` | `info` | `info` and `warning` act the same (nginx error log level `warn`, as upstream); `error` leaves out the warnings (level `error` in the error logs that NPM generates; your own `error_log` lines in custom snippets or the advanced configuration stay as written); `debug` works like `info` and additionally switches on the backend debug output. |

---

## 🌐 Ports

| Port | Protocol | Purpose |
|---|---|---|
| `80` | TCP | HTTP proxy / Let's Encrypt ACME challenge |
| `443` | TCP | HTTPS proxy |
| `81` | TCP | NPM Admin UI |

> ⚠️ Ports `80` and `443` must be available on the host. Disable any other service using these ports before starting.

---

## 🔐 Let's Encrypt / DNS-01

NPM supports DNS-01 challenges for wildcard certificates. In the NPM UI:

```text
SSL Certificates → Add SSL Certificate → Let's Encrypt
→ Use DNS Challenge → select provider (e.g. Cloudflare)
→ enter API credentials
```

For DuckDNS: use the DuckDNS provider and enter your token.

---

## 💾 Data persistence

```text
/data/
├── npm/data/          ← database.sqlite (SQLite mode)
├── npm/letsencrypt/   ← Certificates and ACME data
├── npm/selfheal-backup/ ← Copies of certificate files replaced by the self-repair (may hold private keys)
├── nginx/             ← Generated host configurations
├── custom_ssl/        ← Uploaded certificates
├── logs/              ← Access/error logs
└── keys.json          ← Session key pair, created by NPM
```

HA backups include the app `/data` directory automatically (all persistent files of the app). A certificate repair that succeeded and replaced an existing, non-empty certificate or key file keeps a copy of that file in `npm/selfheal-backup/<timestamp>/`. A repair that fails puts the original files back and removes its copies again. Copies also stay if putting the originals back fails too (the log names the folder) or if the repair is cut off (app killed, power loss); they may then be the only remaining copy, so check before deleting them. The copies can hold private keys, go into the HA backup and are never cleaned up by the app (delete them by hand). With MariaDB the database lives in the MariaDB app: back that app up too.

> The HA `/ssl` folder is mounted read-only (`read_only: true`, and the AppArmor profile allows read access only), so custom nginx snippets can point to files there.
>
> Update note: Let's Encrypt certificates are now written directly to `/data/npm/letsencrypt` and survive every stop or crash. Older versions copied them there every five minutes, so after the update only certificates copied earlier are available. A certificate issued shortly before the last stop of the old version may need to be requested again in NPM.
>
> Publish services over HTTPS (port `443`). Port `80` is needed for HTTP-01 requests and for the redirect from HTTP to HTTPS (also if you use DNS-01).

---

## 🔧 Troubleshooting

| Problem | Fix |
|---|---|
| Port `81` not accessible | Check Network tab — port must be mapped |
| Port `80` / `443` conflict | Stop another service using these ports |
| Let's Encrypt fails | HTTP-01: forward port `80` on your router. DNS-01 needs no port forwarding; check the provider credentials |
| MariaDB connection refused | Verify MariaDB app is running and credentials are correct |
| App stops: `mariadb_host is empty` | Set `mariadb_host` or use `db_type: sqlite` |
| White screen on UI open | Clear browser cache; try direct URL `http://[HA-IP]:81` |

---

## 📜 License

The Home Assistant app wrapper, metadata, Dockerfile, scripts,
workflows and documentation in this directory are licensed under the
Apache License 2.0.

The upstream Nginx Proxy Manager project is not relicensed by this
repository and remains under its upstream license.

Upstream:

- Nginx Proxy Manager: https://github.com/NginxProxyManager/nginx-proxy-manager
- Upstream license: MIT, see upstream repository

Third-party trademarks, logos, names and assets remain the property of
their respective owners.

See also:

- [`../LICENSE`](../LICENSE)
- [`../NOTICE`](../NOTICE)
- [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)