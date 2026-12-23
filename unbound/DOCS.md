# Unbound — Advanced Documentation

This document covers persistent data, backup, and advanced configuration
details beyond the installation/quickstart steps in the README.

## Persistent Data

Everything lives in `/data`, which is the app's own persistent storage. It survives app
restarts, updates and container recreation; no extra `map:` entry is required. The web UI
keeps its state in several files:

| File | Content |
|---|---|
| `config.json` | Server settings (Network, Performance, Cache, Security, Advanced tabs) |
| `blocklists.json`, `whitelist.json` | Blocklist URLs and whitelisted domains |
| `local_records.json` | Local DNS records |
| `stub_zones.json` | Stub zones |
| `blocklist_cache/` | Last successful download of each blocklist (used when a refresh fails; excluded from backups because it is downloaded again) |
| `unbound-control/` | Keys for the control channel, generated on the first start |
| `unbound_queries.log` | Query log (capped at 50 MB, the previous part is kept as `.old`) |

## Backup

A Home Assistant backup includes `/data`, so a full or app backup restores all of the files above.
To copy your DNS setup by hand to another installation, take **all** of `config.json`,
`blocklists.json`, `whitelist.json`, `local_records.json` and `stub_zones.json`, not only
`config.json`.

There are no secrets to manage for this app: Unbound itself doesn't require credentials, and the
web UI has no separate authentication beyond what Ingress/HA already provides. The app has no
backup hooks of its own.

## Forwarding with DNS-over-TLS

Unbound resolves recursively by default. If you add forward servers and switch on
**DNS-over-TLS**, write each server as `IP[@port][#tls-name]`, for example
`1.1.1.1@853#cloudflare-dns.com`. Without the `#tls-name` the connection is encrypted, but
Unbound does not check the server certificate, and the web UI shows a note when you save such
a setup. This app does not offer a DNS-over-TLS **server** for clients: put that in front of it,
for example in AdGuard Home, and use `<ha-host>:5053` as its upstream.

### Three modes (Network tab)

The default is **recursive**. **Use Quad9 DoT** fills in both Quad9 addresses and switches
DNS-over-TLS on; press save to apply.

**Use Quad9 + Cloudflare DoT** asks first, then replaces the forward server list with these four
servers, and also turns DNS-over-TLS on, Fallback to Recursion off and Serve Expired (Cache page)
on. Nothing is applied until you press save.

- `9.9.9.9@853#dns.quad9.net`, `149.112.112.112@853#dns.quad9.net`
- `1.1.1.2@853#security.cloudflare-dns.com`, `1.0.0.2@853#security.cloudflare-dns.com`
  (Cloudflare's malware-blocking resolver)

Two providers keep strict DNS-over-TLS working when one of them is unreachable. The trade-off:
both companies see a part of the names you look up, because Unbound distributes the queries by
response time. Both filter with their own lists, so a name that only one of them blocks can still
be resolved through the other: the protection does not add up.

With Serve Expired on, Unbound still asks upstream first. It answers with an expired entry only if
that takes longer than 1.8 seconds or fails. Blocklists, the whitelist and local records are not
bypassed by this.

| Mode | Settings | If Quad9 is unreachable |
|---|---|---|
| Recursive | no forward servers | not affected; all queries go unencrypted to the authoritative servers |
| Strict | Quad9, DNS-over-TLS on, Fallback to Recursion off | names that are not cached fail |
| Strict, two providers | Quad9 and Cloudflare, DNS-over-TLS on, Fallback to Recursion off | Cloudflare still answers; names that are not cached fail only if both are unreachable |
| Hybrid | Quad9, DNS-over-TLS on, Fallback to Recursion on | Unbound resolves them itself, unencrypted on port 53 |

DNSSEC validation stays local in all three modes. Hybrid also takes the fallback when Quad9
answers `SERVFAIL`.

The Overview (Upstream) and the Network tab show the mode, how many forward servers answer, and
whether hybrid mode used the unencrypted fallback in the last 15 minutes. The app log also gets
a warning when the fallback starts.

### Behind AdGuard Home

Set `<ha-host>:5053` as the **only** upstream and leave AdGuard Home's fallback DNS servers
empty (no Cloudflare or similar). Otherwise queries bypass Unbound and the mode chosen here.

## DNS cache after saving settings

**Save & Apply** keeps the DNS cache when the change cannot make a cached answer
wrong: nothing changed, or only Prefetch, the fast server values, Serve Expired and its TTL, query
and reply logging, the log level, access control, hide identity/version, deny ANY, the rate limits,
the unwanted reply threshold, harden large queries / short buffer size, minimal responses, the
"keep local" switches, very large blocklists, IPv4/IPv6 use and IPv4 preference. The message says
"DNS cache kept." or "DNS cache cleared.". Reset follows the same rule but only reports
"Settings reset to defaults.".

The cache is cleared for every other change (for example forward servers, DNS-over-TLS, DNSSEC,
cache TTLs and sizes, threads), while Custom Config or an overlay file is in use, after a failed
reload, on settings import, and by everything that changes blocklists, the whitelist, local records
or stub zones. **Flush Entire Cache** on the Cache page empties it by hand.

The statistics counters (queries, hits, misses) and the queries-per-second average start again after every reload, also when
the cache is kept.

## Export and import (Advanced tab)

The files are named with date and time, for example `unbound-settings-2026-12-23_0005.json`; the
query log CSV follows the same pattern (`unbound-query-log-...csv`).


One JSON file with the settings, blocklist URLs, whitelist, local records and stub zones. An
import is checked completely first and replaces all of them; if Unbound rejects the result, the
previous files are restored. Files you placed in `/config` are not included.

## ACME DNS-01 (Local Records tab)

A local A or AAAA record hides everything below its name, including `_acme-challenge.<name>`.
Switch **ACME DNS-01** on for a record to let public DNS answer that one name, so a certificate
can be issued for it. The record itself keeps answering with your local address.

## Very large blocklists (Advanced tab)

Default: 10 MiB per list and 500,000 blocked domains in total. With **Allow very large
blocklists**: 64 MiB per list and 3,000,000 domains. Measured: 600,000 names about 340 MB, 2.6 million about 1.2 GB of
memory, which is too much for small hosts. A list that would exceed the total is skipped.

## Hardening options (Security tab)

| Option | Default | Effect |
|---|---|---|
| Rebinding Protection | off | Removes private addresses from answers for public names. Stub zones are exempt automatically. Internal names that live in public DNS and point to a private address stop resolving, so switch it on only if you do not need that. |
| Refuse ANY Queries | off | Minimal answer to `ANY` queries (amplification abuse). |
| Harden Large Queries / Short Buffer Size | on | Refuse very large queries and ignore EDNS buffers below 512 bytes. |
| Rate Limit (per zone) | 0 (off) | Queries per second sent to the servers of one zone. |
| Rate Limit (per client IP) | 0 (off) | Queries per second accepted from one client. A forwarder such as AdGuard Home sends everything from one address, so keep this high or off in that setup. |
| Unwanted Reply Threshold | 10000000 | Flushes the cache after that many unsolicited replies (cache poisoning protection). 0 = off. |

**Listen on IPv6** (Network tab, restart required) also binds `::0`. Switch it on only if the app's
container network has IPv6; without it Unbound cannot bind the address and does not start.

## Custom `unbound.conf` and Overlay Files

See the README's "Custom Configuration" and "Overlay Files" sections for the
full mechanism (`unbound-overlay.conf` / `unbound-extra.conf` under
`/addon_configs/<slug>_unbound/`). In short:

- **Full custom config**: enable "Custom Config" in the web UI, then place a
  complete `unbound.conf` at the app config path. When enabled, all GUI
  settings are ignored.
- **Overlay files**: keep GUI-managed settings but inject a few extra
  `server:` directives or whole top-level sections (`auth-zone:`, `view:`)
  that the GUI doesn't expose.

In custom config mode your `unbound.conf` must keep a `remote-control:` section with the key and
certificate files from `/etc/unbound/` (see the generated config for the paths); otherwise the
statistics, cache flush and reload in the web UI do not work.

If the combined configuration fails `unbound-checkconf` validation, the
app automatically falls back to GUI-only settings and surfaces the
validation error in the **Advanced** tab, so a bad snippet never takes DNS
resolution down.

## Log Level

The app option `log_level` (default `info`) sets the log detail of the whole app: the start-up
script, the web UI (Python) and Unbound itself.

| `log_level` | Unbound `verbosity` | Web UI log |
|---|---|---|
| `fatal` | 0 | critical messages only |
| `error` | 0 (errors and warnings only) | errors and critical messages |
| `warning` | 0 | warnings and errors |
| `notice`, `info` (default) | 1 | info |
| `debug` | 2 | debug |
| `trace` | 4 | debug |

The **Verbosity** field in the web UI (Logging) shows the value in use. It follows `log_level`
and cannot be changed there; an older value in a saved configuration or an imported settings
file is ignored. In custom config mode your own `unbound.conf` decides. `debug` and `trace`
write much more log (and so more to the system journal): use them only while looking for a problem.

Unbound lines in the app log carry a readable time (`2026-12-18T12:34:56+01:00`, in the time
zone of the host). While **Log Queries** or **Log Replies** is on, Unbound writes everything to
`/data/unbound_queries.log`, where the time stays a Unix timestamp because the Query Log tab
reads it. The app copies every line that is not a query or reply to the app log (with a readable
time), so errors and start-up messages stay visible there. Nothing extra is written to `/data`.

## Names that stay local

Under **Security** the web UI can keep names local: Unbound answers them itself (NXDOMAIN when
there is no Local Record) and never sends them to the forward servers or the root servers.

- **Keep .local Local**: on by default (mDNS). `.local` belongs to multicast DNS
  (RFC 6762); clients look it up with mDNS, so a DNS server has nothing to say about it. Without
  this switch such queries went to the forward servers and, in hybrid mode, unencrypted to the
  root servers. Turn it off only if a DNS server of your network really serves `.local`.
- **Keep home.arpa / .lan / .home Local**: off by default.

Local Records and Stub Zones under a kept name keep working (a stub zone below it gets its own
more specific exception). Zones you define yourself in `unbound-overlay.conf` or
`unbound-extra.conf` are not looked at: if such a file declares `local-zone: "local."` itself,
Unbound logs `duplicate local-zone` and the file's setting wins; forward or auth zones for a kept
name in those files are answered by the local zone first while the switch is on, so turn the switch off for them.

## Upstream status

The Overview and Network tabs show whether the forward servers answer, from Unbound's infra
cache (kept for about 15 minutes):

- **answering**: no timeouts recently.
- **answering with timeouts** (yellow): Unbound had a timeout, for example for one query type,
  but the server works. This clears by itself.
- **not reachable**: Unbound has backed off from the server (retransmission timeout of 12 s or more).
  With a second server answering the display is yellow ("Unbound uses the other").
- **Fallback used** (red, hybrid mode only): Unbound contacted servers outside the forward
  list in the last 15 minutes. A likely cause is that queries were resolved recursively
  (unencrypted, on port 53), but the check only sees the contact, not the port or what was
  asked. Addresses of your stub zones do not count. Servers from your own overlay files
  (forward or auth zones) cannot be told apart from the root servers and do count in hybrid
  mode. In hybrid mode this also happens when a forward server answers SERVFAIL for a single
  name (for example a domain with broken DNSSEC) and Unbound then tries it recursively.

The page asks for the upstream status every 30 seconds, the statistics every 10 seconds.

## Local and external access

**Local (LAN):** DNS listens on `5053` (tcp/udp). Point your router, AdGuard upstream or clients at `<ha-host>:5053`. The web UI is Ingress-only (port 2137 is not mapped) and relies on the Home Assistant login; it has no login of its own, so the app rejects every request that does not come from the Ingress gateway. By default only private networks may query the resolver (access control).

**External (internet):** **never forward `5053`.** An open resolver can be abused for DNS amplification attacks. If your router can only forward port 53, use a NAT redirect inside the LAN only.
