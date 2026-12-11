# Home Assistant App: ntfy

Self-hosted push notification service. Send notifications to your phone, desktop or browser via a simple HTTP POST — no third-party servers, fully under your control.

---

## Quick Start

### Step 1 — Install the app

1. **Settings → Apps → App Store** → ⋮ (top right) → **Repositories**
2. Add: `https://github.com/pol4rfuchs/ha-apps`
3. Search for **ntfy**, click **Install**

### Step 2 — Configure

Go to the app **Configuration** tab and set at minimum:

```yaml
admin_username: admin
admin_password: your-secure-password
```

This creates an admin account automatically on first start. All other settings are optional.

### Step 3 — Start

Click **Start**. Check the **Log** tab — you should see:

```
Starting ntfy app …
Admin user 'admin' ready
HA integration token created:
  tk_XXXXXXXXXXXXXXXX
  Saved to: /data/ntfy/ha_token.txt
Starting ntfy on port 4280 (open it at http://<ha-host>:4280)
```

### Step 4 — Open the web UI

> ⚠️ **Ingress is not supported** — ntfy's web app uses absolute asset paths and shows a white screen inside Home Assistant's Ingress frame. Open ntfy directly (the *Open Web UI* button of the app does this):

```
http://homeassistant.local:4280
```

Log in with the `admin_username` / `admin_password` you configured.

---

## Token Auto-Provisioning

On first startup, the app automatically creates a persistent API token for the admin user and saves it to:

```
/data/ntfy/ha_token.txt
```

The **Log** tab shows only the start of the token (`tk_ab12cd34…`). The full token is not printed. A readable copy is placed in the app config folder on every start:

```
/addon_configs/<slug>_ntfy/ha_token.txt
```

Open it through Samba, the SSH app or the File editor and store the token in `secrets.yaml`:

```yaml
ntfy_token: tk_XXXXXXXXXXXXXXXX
ntfy_auth_header: "Bearer tk_XXXXXXXXXXXXXXXX"
```

On subsequent restarts the file already exists — no duplicate token is created.

If the token is lost or exposed, revoke it in the ntfy Web UI (Account → Access Tokens), delete `/data/ntfy/ha_token.txt` and restart the app to generate a new one. Deleting the file alone does not invalidate the old token.

---

## Admin / Management UI

This app no longer ships its own management UI. For a full web-based admin interface, install the separate **ntfy_manager** app (same repository).

`ntfy_manager` talks to this app's API directly — no extra configuration needed here once both are running. It covers:

- **Overview** — health, version, stats, uptime, user count
- **Send** — compose and send test notifications, with live preview
- **Users** — create, delete, change password
- **Tokens** — create personal access tokens
- **Access Control** — per-user, per-topic permissions (wildcards supported, e.g. `alerts-*` or `*`)
- **Reservations** — reserve topics for your account
- **Messages** — browse cached notifications across topics
- **Server** — connection info + auto-generated `rest_command` snippet for `configuration.yaml`
- **Debug** — live SSE connection monitor

See the ntfy_manager app's own documentation for setup, login, and a page-by-page walkthrough.

---

## Home Assistant Integration

### Option A — HA ntfy Integration (recommended)

1. **Settings → Devices & Services → Add Integration** → search **ntfy**
2. Enter server URL: `http://homeassistant.local:4280`
3. Enter your admin username and the token from `ha_token.txt` (or create one in the Tokens tab)

### Option B — rest\_command (manual)

The **ntfy_manager** app's Server tab generates this snippet automatically with your actual base URL. Add to `configuration.yaml`:

```yaml
rest_command:
  ntfy_notify:
    url: "http://homeassistant.local:4280/{{ topic }}"
    method: POST
    headers:
      Authorization: !secret ntfy_auth_header
      Title: "{{ title | default('') }}"
      Priority: "{{ priority | default('3') }}"
      Tags: "{{ tags | default('') }}"
    payload: "{{ message }}"
    content_type: "text/plain"
```

Store the token in `secrets.yaml`:

```yaml
ntfy_token: tk_XXXXXXXXXXXXXXXX
```

Automation example:

```yaml
action:
  - service: rest_command.ntfy_notify
    data:
      topic: alerts
      message: "Front door opened"
      title: "Door Alert"
      priority: "4"
      tags: "door,warning"
```

---

## Configuration Reference

| Option | Default | Description |
|--------|---------|-------------|
| `log_level` | INFO | `TRACE` / `DEBUG` / `INFO` / `WARN` / `ERROR` |
| `base_url` | — | External URL (e.g. `https://ntfy.your-domain.com`). Required for attachments, iOS push, and **UnifiedPush / Matrix Push Gateway**. |
| `behind_proxy` | false | Set to `true` if running behind Nginx / Traefik / Caddy |
| `auth_default_access` | deny-all | Unauthenticated access: `deny-all` · `read-only` · `write-only` · `read-write` |
| `enable_signup` | true | Allow self-registration via web UI. Needs `enable_login`: while login is off, sign-up is switched off automatically and the log says `enable_login is off, disabling enable_signup`. |
| `enable_login` | true | Show login form in web UI. |
| `enable_reservations` | true | Allow users to reserve topic names. Reservations need login. This option does not limit the admin user (not checked for regular users). |
| `cache_duration` | 12h | How long messages are cached (e.g. `12h`, `7d`). Applies to other users and anonymous visitors, not to the admin (see *Limits of the admin user*). |
| `attachment_file_size_limit` | 15M | Max size per attachment — requires `base_url` |
| `attachment_total_size_limit` | 5G | Total attachment storage — requires `base_url` |
| `attachment_expiry_duration` | 3h | How long attachments are kept |
| `visitor_attachment_total_size_limit` | 1G | Attachment storage per visitor |
| `visitor_attachment_daily_bandwidth_limit` | 5G | Attachment download bandwidth per visitor and day |
| `keepalive_interval` | 45s | Keepalive for SSE/WebSocket connections |
| `manager_interval` | 3m | Interval of ntfy's cleanup (manager) run |
| `visitor_request_limit_burst` | 1000 | Requests a visitor may burst |
| `visitor_request_limit_replenish` | 1s | How fast the request allowance refills |
| `visitor_message_daily_limit` | 1000000 | Messages per visitor and day |
| `message_size_limit` | 4096 | Maximum message size in bytes |
| `upstream_base_url` | — | iOS push: set to `https://ntfy.sh` — requires `base_url` |
| `admin_username` | — | Admin account username — created automatically on startup |
| `admin_password` | — | Admin account password |

**Admin account at every start.** If the user `admin_username` exists, its password is set to `admin_password` and its role to admin; if not, it is created. Failures of the ntfy commands are logged as warnings (`ntfy: … failed`), not hidden. If you change `admin_username`, the new name is created with `admin_password`; the old admin account stays and has to be removed by hand (`ntfy user del <name>`, see *CLI Access*).

**Limits of the admin user.** The admin user has its own tier ("admin tier") with its own limits: message cache 365 days, attachment limits of its own. The options `cache_duration` and `attachment_*` apply to other users and to anonymous visitors, not to the admin.

---

## CLI Access (docker exec)

When you exec into the container, `NTFY_AUTH_FILE` is set automatically — no manual export needed:

```bash
# These all work immediately without any setup:
ntfy user list
ntfy access
ntfy token list admin
```

Three wrapper functions are also available to avoid interactive password prompts:

```bash
# Add user (role defaults to "user")
ntfy_adduser myuser mypassword
ntfy_adduser myadmin mypassword admin

# Change password
ntfy_passwd myuser newpassword

# Create token
ntfy_token myuser "Home Assistant"
```

Running the raw `ntfy user add` or `ntfy user change-pass` commands directly will still prompt for a password interactively — use the wrappers above instead.

---

## Reverse Proxy (Nginx)

```nginx
location / {
    proxy_pass http://localhost:4280;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_buffering off;
    proxy_read_timeout 3600s;
}
```

Set `behind_proxy: true` and `base_url: "https://ntfy.your-domain.com"`.

---

## UnifiedPush (Android Push via Element / FluffyChat)

ntfy can act as a **UnifiedPush distributor** and as a **Matrix push gateway** — this lets Android clients like Element or FluffyChat receive push notifications through your own server, without Google FCM.

### Requirements

**`base_url` must be set.** Without `base_url` the Matrix push gateway endpoint (`/_matrix/push/v1/notify`) is not active. A clear warning appears in the log at startup.

### How it works

```
Element Android
  → selects ntfy as the UnifiedPush distributor
  → registers with your ntfy server (the topic is created automatically)
  → registers as a pusher with Synapse:
      Push gateway URL: https://ntfy.your-domain.tld/_matrix/push/v1/notify

Synapse
  → sends message pushes to the ntfy gateway
  → ntfy delivers the message to your device

No Google, no Firebase, no external service.
```

### Step-by-step setup

**1. ntfy app:** set `base_url` to your external ntfy URL and restart the app. The log shows:
```
UnifiedPush / Matrix Push Gateway active:
  https://ntfy.your-domain.tld/_matrix/push/v1/notify
```

**2. ntfy app on Android:** install the F-Droid version (the Play Store version has no UnifiedPush). Set the server in the app settings to your `base_url`. The app then runs in the background as the UnifiedPush distributor.

**3. Element Android:** Settings → Notifications → select ntfy as the distributor. Element registers with Synapse automatically. No manual changes in Synapse are needed.

**4. Check:** is the gateway reachable?
```bash
curl -X POST https://ntfy.your-domain.tld/_matrix/push/v1/notify
# Expected response: 400 Bad Request (no JSON) — the gateway is active
```

### Auth note

The endpoint `/_matrix/push/v1/notify` is exempt from the normal ACL and always public — even if `auth_default_access: deny-all` is set. Synapse must be able to reach the endpoint without credentials.

---

## iOS Push Notifications

For native iOS push (no polling), set:

```yaml
upstream_base_url: "https://ntfy.sh"
base_url: "https://ntfy.your-domain.com"
```

---

## Backup

All data is stored in `/data/ntfy/` and included in HA backups automatically:

| Path | Contents |
|------|----------|
| `user.db` | Users, passwords, tokens, ACL rules |
| `ha_token.txt` | Auto-provisioned HA integration token |
| `cache/cache.db` | Message cache |
| `attachments/` | File attachments (only if `base_url` is set) |

---

## AppArmor

The app runs with an AppArmor profile (`apparmor.txt`, `apparmor: true`). The Supervisor loads it when the app is installed and reloads it when the app is updated. What the profile allows:

- **Write access** only to `/data`, `/tmp`, `/run` and the app's own folders (`/config`, `/etc/ntfy`). Other files are read-only or not accessible (apart from the usual device files such as `/dev/null`).
- **Programs and scripts** run only from the system folders of the image and the app's own program folders.
- **Capabilities:** the standard Docker set without `net_raw`.
- **Network:** TCP, UDP, IPv4/IPv6, Unix sockets and netlink; no raw or packet sockets.
- **Mount:** denied.

Tested by the maintainer on a Raspberry Pi 4 with HAOS 18.5, AppArmor enforcing: start, restart, sending and fetching messages, attachments, all access modes, and a restart of the whole system; no "Permission denied" appeared. Not tested: updating an app while its profile is loaded.

**If an extension of your own reports "Permission denied":** the profile blocked an access. Write to `/data` instead, or to `/tmp` for temporary files. The kernel log of the host shows `apparmor="DENIED"` lines with the blocked path (visible on the HAOS console or through the developer SSH access). If the app itself needs the path, open an issue in the repository with that line; the profile is changed in `apparmor.txt` and arrives with an app update.

## Local and external access

**Local (LAN):** open `http://<ha-host>:4280`. The web UI and API require a login for everything by default (`auth_default_access: deny-all`). There is no Ingress, so Home Assistant's own authentication does not apply. The app has no `ssl` option; HTTPS is only possible through a reverse proxy.

**External (internet):** recommendation **ok, but only through a reverse proxy with TLS** (for example Nginx Proxy Manager, see *Reverse Proxy* above). iOS push and UnifiedPush need `base_url` set to a publicly reachable address, which should be an HTTPS address. Before you expose it, set `enable_signup: false` (with the default `true`, anyone who can reach the port can create an account) and keep `auth_default_access` on `deny-all`. A VPN is the safer choice if only your own devices publish and subscribe. Do not forward port `4280` itself to the internet.

**Data leaving your network:** `upstream_base_url` is empty by default. Only if you set it to `https://ntfy.sh` for iOS push (see *iOS Push Notifications*) does the app send push requests there (opt-in).

**Public endpoint:** the UnifiedPush gateway path `/_matrix/push/v1/notify` is deliberately reachable without a login (see *UnifiedPush* above). If you publish the app, this path is public too.

---

## Known Limitations

| Issue | Explanation |
|-------|-------------|
| **White screen inside Home Assistant** | ntfy's SPA uses absolute asset paths — incompatible with HA Ingress. Use the direct URL `:4280` or the *Open Web UI* button. |
| **Token listing not available via API** | ntfy's REST API has no endpoint to list a user's existing tokens. Create tokens via ntfy_manager's Tokens tab; view/revoke existing ones in the ntfy Web UI → Account → Access Tokens. |
| **Cannot change a user's role after creation** | ntfy's API has no endpoint for role changes on existing users. Workaround: set `admin_username` in this app's config for admin accounts. |
| **Cannot delete/modify admin accounts via the API** | ntfy returns 401 for admin-role accounts on these endpoints. Manage admin accounts via this app's configuration only. |
| **`hijacked connection` in logs** | Harmless — appears when a client drops a WebSocket/SSE connection unexpectedly. No action needed. |
| **Interactive password prompt in raw CLI** | `ntfy user add` and `ntfy user change-pass` prompt for a password when called directly. Use the `ntfy_adduser` / `ntfy_passwd` wrapper functions instead. |
