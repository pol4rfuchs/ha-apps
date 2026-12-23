# Changelog

## [1.26.3-ha4-pol4r1] - 2026-12-23

- Feature: Save & Apply keeps the DNS cache when the change cannot make a cached answer wrong; the message says whether it was kept or cleared.
- Feature: button "Use Quad9 + Cloudflare DoT" fills in two DNS-over-TLS providers after a confirmation.
- Change: exported settings and query log files carry date and time in their names.
- Fix: the hidden message box no longer shows at the bottom right.
- Fix: the Cache page describes hit rate, hits and Serve Expired as Unbound 1.26.3 behaves.
- Fix: queries/sec is averaged over the time since the last reload instead of since the daemon start, so it is no longer too low after saving settings.
- Fix: the "?" help texts are visible on narrow screens; there they open above the bottom bar. On wide screens they open above the icon when there is no room below.

## [1.26.3-ha3-pol4r1] - 2026-12-19

- Fix: raise the `haNN` part of the version (ha2 to ha3) so Home Assistant offers the update. Home Assistant does not see a change that only raises `pol4rN` (1.26.3-ha2-pol4r1 to 1.26.3-ha2-pol4r2) as an update.
- No change to the content compared with 1.26.3-ha2-pol4r2: same web UI, options, ports and data formats.

## [1.26.3-ha2-pol4r2] - 2026-12-19

- Change: the web UI is redesigned: grouped sidebar, bottom navigation on narrow screens, KPI cards and a light/dark theme that follows the system until the theme button is pressed (a stored choice wins).
- Feature: an activity chart "since this page was opened" on Overview (browser memory only, nothing is stored).
- Feature: CSV export of the loaded query log rows (all cells quoted, formula-safe).
- Feature: DNSSEC secure/bogus counters on the Security page when Unbound reports them.
- Change: a Content-Security-Policy meta tag restricts the page to its own origin.
- No change to options, ports, data formats or the JSON APIs.

## [1.26.3-ha2-pol4r1] - 2026-12-18

- Fix: names under `.local` (multicast DNS) are answered by Unbound itself (NXDOMAIN when there is no local record) instead of being sent to the forward servers and, in hybrid mode, unencrypted to the root servers. New switch "Keep .local Local" in the Security tab, on by default; turn it off if a DNS server of your network serves `.local`. Local Records and Stub Zones under `.local` keep working.
- Feature: optional switches to keep `home.arpa`, `.lan` and `.home` local the same way (off by default).
- Fix: the app option `log_level` now also sets Unbound's verbosity (fatal, error, warning: 0; notice, info: 1; debug: 2; trace: 4) and the web UI's log level. The Verbosity field in the web UI shows the value in use and no longer overrides it: a saved value above 1 is ignored.
- Change: Unbound lines in the app log carry a readable time (`2026-12-18T12:34:56+01:00`). With Log Queries or Log Replies on, Unbound's other messages (start, errors) are copied to the app log again; the query log file keeps its format. The start lines of the current run are always included, earlier runs are not repeated.
- Fix: the upstream status no longer marks a working forward server as down because of a single timeout of one query type. A server is answering, answering with timeouts (yellow) or not reachable (backed off); several infra cache lines of one server are combined; addresses of your stub zones no longer count as "fallback used". The app log no longer says "Forward servers not answering" while a forward server answers.
- Change: the web UI shares the result of `unbound-control stats_noreset` and `dump_infra` between requests for a few seconds and asks for the upstream status every 30 seconds instead of every 10 seconds, so fewer web server threads wait on `unbound-control`, and the web server runs 8 threads instead of 4, so a few open dashboards plus a long reload no longer fill the queue ("Task queue depth" warnings).
- Fix: the startup line asks the Supervisor again if the app version comes back empty and says so instead of printing `()`.

## [1.26.3-ha1-pol4r1] - 2026-12-16

- Security: update Unbound to 1.26.3 (Renovate PR #1115), fixing 11 upstream CVEs (two critical, two high, six medium and one low).
- Security: address DNS-over-QUIC code execution and logging crashes (CVE-2026-133557, CVE-2026-133569, CVE-2026-131913).
- Security: fix DNS query and stream processing crashes, DNSCrypt memory disclosure and TCP denial-of-service issues (CVE-2026-129515, CVE-2026-129554, CVE-2026-133572, CVE-2026-134909, CVE-2026-137154).
- Fix: address fast-reload crashes and DNS64 PTR synthesis (CVE-2026-134904, CVE-2026-134918, CVE-2026-134912).
- Build: verified the upstream tarball checksum against NLnet Labs' published SHA256; amd64 and aarch64 test builds passed without changes to the required build dependencies or configure flags.
- Upstream release notes: https://github.com/NLnetLabs/unbound/releases/tag/release-1.26.3

## [1.26.2-ha10-pol4r1] - 2026-12-07

- Change: upstream status is yellow, not red, when one forward server had timeouts and another still answers. Red is kept for no server answering, DoT off or the unencrypted fallback.

## [1.26.2-ha9-pol4r1] - 2026-12-07

- Feature: upstream status in the Overview and the Network tab: mode, forward servers answering, DoT on or off, and whether hybrid mode used the unencrypted fallback in the last 15 minutes. The app log warns when the fallback starts.
- Change: "Allow very large blocklists" shows the measured memory use below the switch.

## [1.26.2-ha8-pol4r1] - 2026-12-07

- Security: AppArmor is switched on. The old profile did not let the app start; it now allows the control key setup (`unbound-control-setup`, `openssl`), `CAP_KILL` and signals between the app's processes.
- Fix: a Home Assistant restore reset the query log to `root:root`, so Unbound stopped writing it.
- Fix: a custom `unbound.conf` that includes the blocklist and local record files (such as a copy of the generated one) failed the check at start, and the app used the web UI settings instead.
- Fix: "Validate Custom Config" works under AppArmor.

## [1.26.2-ha7-pol4r1] - 2026-12-07

- Feature: export and import all web UI settings as one JSON file (Advanced tab). Files in `/config` are not included.
- Feature: per record ACME DNS-01 exception for local A and AAAA records.
- Feature: blocklists accept wildcard lines (`*.domain`). New setting "Allow very large blocklists": 64 MiB per list and 3,000,000 domains instead of 10 MiB and 500,000. Millions of names need more than 1 GB of memory.
- Change: the limit per list is 10 MiB (was 5 MiB) and there is a new limit of 500,000 blocked domains in total; a list that would exceed it is skipped.

## [1.26.2-ha6-pol4r1] - 2026-12-07

- Feature: new setting "Fallback to Recursion" (`forward-first`) in the Network tab, off by default. Together with forward servers and DNS-over-TLS it selects strict or hybrid forwarding.
- Feature: button "Use Quad9 DoT" fills in both Quad9 addresses with TLS name and switches DNS-over-TLS on.
- Fix: switching DNS-over-TLS on in the web UI failed certificate verification until the app was restarted.
- Docs: the three resolving modes and the AdGuard Home setup; license notice for fenio/ha-addons added.

## [1.26.2-ha5-pol4r1] - 2026-11-13

- Fix: `config.yaml` uses the current `app_config` map type instead of the legacy `addon_config`, so the Supervisor no longer logs a deprecation warning. The app config folder (`/config` in the container, `/addon_configs/<slug>_unbound/` on the host) is unchanged.

## [1.26.2-ha4-pol4r1] - 2026-11-12

- Feature: new hardening settings in the Security tab: DNS rebinding protection (off by default, stub zones are exempt), refuse `ANY` queries (off), `harden-large-queries` and `harden-short-bufsize` (on), per-zone and per-client rate limits (0 = off) and the unwanted-reply threshold (10,000,000, was Unbound's default of off). The defaults change no resolving behaviour.
- Feature: optional IPv6 listener (`::0`) in the Network tab, off by default, restart required.
- Change: the "restart required" note now also covers the IPv6 listener.
- Docs/UI: "add-on" and "addon" in descriptions, tooltips and docs are now "app" (folders, slugs, `addon_config` and `/addon_configs/` stay as they are).

## [1.26.2-ha3-pol4r1] - 2026-11-12

- Fix: an invalid entry in the saved local DNS records (a value that is not an IP address, a TTL outside 30-86400, hand-edited or left by an older version) was copied into the Unbound config at every add-on start. `unbound-checkconf` then rejected the config and the add-on did not start, so DNS stayed down. The start now uses the same code as "Add record" and skips invalid entries with a log line.
- Fix: access control networks and forward servers are validated when settings are saved (CIDR, `IP[@port][#tls-name]`). Entries with line breaks or other characters could previously turn into extra `unbound.conf` directives.
- Fix: the query log was only capped at 50 MB when the config was generated, so a long-running add-on could fill `/data`. The size is now checked every 10 minutes.
- Change: saving forward servers with DNS-over-TLS on, but without `#tls-name` (for example `1.1.1.1@853#cloudflare-dns.com`), shows a note: the connection is encrypted, but the server certificate is not verified. Tooltips and placeholders show the full syntax.
- Web UI: the layout no longer overflows the screen on phones (Local Records, Stub Zones and all settings tabs), the Query Log tab reloads each time it is opened and has a Refresh button, its hint now points to Advanced > Logging instead of a non-existing app option, and a failing statistics request shows a message instead of staying on "--". "Reset to Defaults" is labelled "Reset ALL Settings to Defaults" because it resets every tab. The dark-mode hover colour of green buttons was semi-transparent and is fixed.
- Docs: the backup section listed only `config.json`; blocklists, whitelist, local records and stub zones live in their own files. Added notes on forwarding with DNS-over-TLS, on `remote-control` in custom config mode, and on how clients reach port 5053. Corrected the app name in the README and stale version references.

## [1.26.2-ha2-pol4r1] - 2026-10-25

- Fix: a stub zone with an invalid address (for example `192.168.1.1:53` instead of `192.168.1.1@53`) was saved even though the web UI reported an error. From then on every settings change failed, and the next add-on start aborted, so DNS stayed down. Stub zones are now validated, a zone rejected by `unbound-checkconf` is removed again, and invalid entries saved by older versions are skipped at start.
- Fix: Adblock/AdGuard blocklists (`||domain^`, the main format of OISD and Hagezi) produced 0 domains without an error. Domain rules are now read; exceptions (`@@`) and rules with modifiers are skipped.
- Fix: with "log queries" and "log replies" both on, the query log and the top domains counted every query twice.
- Fix: whitelisting a subdomain of a blocked domain (e.g. `keep.example.com` while `example.com` is listed) had no effect. Whitelist entries are now validated as domains.
- Change: blocked domains now resolve to `0.0.0.0` / `::` (`always_null`, like Pi-hole's default) instead of REFUSED, which made some clients retry their next DNS server and bypass the block.
- Change: if a blocklist download fails, the last successful copy stays in use instead of dropping the list until the next refresh.
- Web UI: "reload failed" is no longer shown as a success, a warning appears before saving an empty access-control list, placeholders for local records and stub zones show the expected syntax (`.home.arpa` instead of mDNS `.local`, IP for PTR, `IP@port`), and HTML escaping covers quotes.
- Web UI: the dashboard stops refreshing the statistics while its tab is hidden (each refresh runs `unbound-control`), and refreshes once when it becomes visible again.

## [1.26.2-ha1-pol4r1] - 2026-10-22

- Bump Unbound to 1.26.2 (automated by Renovate PR #631, checksum-verified against NLnetLabs' published sha256).
- Upstream release notes: https://nlnetlabs.nl/projects/unbound/download/


## [1.26.1-ha3-pol4r1] - 2026-10-17

- Fix: blocklists in plain domain-per-line format were dropped on every add-on start. `run.sh` only understood the hosts format (`0.0.0.0 domain`), the web UI refresh both, so after a restart such lists blocked nothing until a manual refresh or the 24-hour auto-refresh. The start now uses the same code as the web UI refresh (one parser, same whitelist handling).
- Fix: if `unbound` crashed, the whole add-on exited and stayed down (state "Error") unless the Supervisor's Watchdog switch was on. `run.sh` now starts Unbound again after an unexpected exit (up to 5 restarts within 5 minutes, then it exits with Unbound's exit code so a broken configuration does not loop forever).

## [1.26.1-ha2-pol4r1] - 2026-10-11

- Security: the web UI now rejects every request that does not come from the Home Assistant Ingress gateway (`172.30.32.2`) or loopback. The UI has no login of its own, so before this other containers on the add-on network could reach it directly.


## [1.26.1-ha1-pol4r1] - 2026-09-24

- Bump Unbound to 1.26.1 (automated by Renovate PR #412, checksum-verified against NLnetLabs' published sha256).


## [1.26.0-ha1-pol4r1] - 2026-08-06

- Bump Unbound 1.25.2 → 1.26.0 (upstream feature + bugfix release, no
  additional CVEs since 1.25.2). Notable upstream changes: new
  `block_aaaa` / `block_a_wdata` / `block_aaaa_wdata` local-zone types,
  `max-transfer-size`/`max-transfer-time` hardening for auth-zone/RPZ
  transfers, and a heap out-of-bounds write fix in `outside_network_create()`.
- No add-on config schema or Dockerfile build-flag changes required for
  this bump; checksum verification against NLnetLabs' published
  sha256 remains automatic at build time.


## 1.25.1-ha8-pol4r1

- Fix: AppArmor profile blocked bashio's default `mktemp` temp files
  (`/tmp/tmp.*`), causing `cannot create temp file for here-document:
  Permission denied` in `jq.sh` on container restart and leaving the
  startup banner's app name/version blank. Added explicit allow rule
  for bashio's default mktemp naming pattern.

## [1.25.1-ha7-pol4r1] - 2026-06-28

- Verify the Unbound source tarball against NLnet Labs' official
  sha256 checksum before building (supply-chain hardening for the
  source build introduced in ha1).
- Replace world-writable (umask 000) query log creation with a
  group-owned, mode-0660 file. Root joins the `unbound` group at
  build time so app.py can still write/clear the log without needing
  CAP_CHOWN at runtime — closes an undocumented exception to our own
  "no chmod 666" baseline in SECURITY.md.
- Add `harden-algo-downgrade` and `harden-below-nxdomain` to the
  generated unbound.conf. The latter is config-level defense-in-depth
  for the ghost-domain CVE class (CVE-2026-40622) fixed in the 1.25.1
  binary.
- AppArmor: drop the unused `sys_chroot` capability (chroot is
  disabled), and restrict `/etc/unbound/**` to owner-only write so
  the privilege-dropped daemon can no longer modify its own config.
- Give `run.sh`'s two `mktemp` calls explicit templates matching the
  AppArmor `/tmp/unbound-*` glob, instead of relying on the bare
  `/tmp/ rw` rule for unmatched default mktemp filenames.

## [1.25.1-ha6-pol4r1] - 2026-06-28

- Verify the Unbound source tarball against NLnet Labs' official
  sha256 checksum before building (supply-chain hardening for the
  source-build introduced in ha1).
- Replace world-writable (umask 000) query log creation with a
  group-owned, mode-0660 file — closes an undocumented exception to
  our own "no chmod 666" baseline.
- Add `harden-algo-downgrade` and `harden-below-nxdomain` to the
  generated unbound.conf. The latter is config-level defense-in-depth
  for the ghost-domain CVE class (CVE-2026-40622) fixed in the 1.25.1
  binary.
- AppArmor: drop the unused `sys_chroot` capability (chroot is
  disabled), and restrict `/etc/unbound/**` to owner-only write so
  the privilege-dropped daemon can no longer modify its own config.
- Give `run.sh`'s two `mktemp` calls explicit templates matching the
  AppArmor `/tmp/unbound-*` glob, instead of relying on the bare
  `/tmp/ rw` rule for unmatched default mktemp filenames.

## [1.25.1-ha5-pol4r1] - 2026-06-28

- Cosmetic: disable Unbound's pidfile entirely (`--with-pidfile=""`).
  It was written before the privilege drop to `unbound`, and the
  container's missing CAP_DAC_OVERRIDE made that fail with
  "Permission denied" — non-fatal (Unbound started fine regardless),
  but noisy. Not needed under s6 process supervision anyway.

## [1.25.1-ha4-pol4r1] - 2026-06-28

- Fix Unbound startup crash from the ha3 fix attempt: runtime `chown` on
  `/var/run/unbound` failed with "Operation not permitted" — the
  container lacks `CAP_CHOWN` at runtime (same AppArmor capability gap
  as the original root.key fix). Switched Unbound's pidfile/run-dir to
  `/var/lib/unbound` instead, which is already proven to keep its
  ownership across restarts without needing any runtime chown.

## [1.25.1-ha3-pol4r1] - 2026-06-28

- Fix Unbound startup crash: `cannot open pidfile ... Permission denied` /
  `Could not chdir to /var/run/unbound: Permission denied`. s6-overlay
  resets `/run` fresh on every container start, so the build-time
  chown/chmod on `/var/run/unbound` never survived into the running
  container. Now recreated and chowned at the top of `run.sh` on
  every start.

## [1.25.1-ha2-pol4r1] - 2026-06-28

- No functional change — re-tag to force Supervisor to detect an update.
  The 1.25.1-ha1-pol4r1 image was rebuilt after a Dockerfile fix
  (multi-stage ARG/FROM ordering, see commit fixing the
  "base name (${BUILD_FROM}) should not be blank" build failure),
  but Supervisor compares version strings, not image digests, so the
  unchanged version number never surfaced as an available update.
  
## [1.25.1-ha1-pol4r1] - 2026-06-27

- Rebase on Alpine 3.24 (hassio-addons/base v20.2.0) and bump Unbound 1.24.2 → 1.25.1
- Security release upstream: 11 CVEs fixed, including a remote-code-execution risk in DNSSEC validation (CVE-2026-33278), cache-poisoning fixes, several crash fixes, and a mitigation for the "Jiggle Attack"
- No add-on config schema changes — existing settings keep working as-is

## [1.24.2-ha39-pol4r1] (2026-06-27)

### Bug Fixes

* **unbound:** drop privileges to unbound user to prevent root.key permission crash ([8a11628](https://github.com/pol4rfuchs/ha-apps/commit/8a11628880d1d33f9bf8812d0bb55b6987447646))

## [1.24.2-ha38] - 2026/05/23

- Fix DNS-over-TLS forwarding: emit `tls-cert-bundle: "/etc/ssl/cert.pem"` when forward TLS is enabled so upstream certs validate against the system CA store — without this, every DoT handshake failed with "self-signed certificate in certificate chain" (issue #19)
- Pin `ca-certificates-bundle` explicitly in the image so the bundle is guaranteed present regardless of openssl's transitive deps

## [1.24.2-ha37] - 2026/05/22

- Add overlay-file mode: when the standard custom-config toggle is off, the addon now picks up `/config/unbound-overlay.conf` (injected at the end of the generated `server:` block) and `/config/unbound-extra.conf` (appended after `server:` for full top-level sections like `auth-zone:` / `view:` / `forward-zone:`) — closes issues #10 and #11
- Overlay files are opt-in by presence; existing users with `custom_config: false` or `true` are unaffected unless they drop one of the new filenames
- If `unbound-checkconf` rejects the combined config, the addon retries without overlays, logs a warning, and surfaces the error in the Advanced tab so DNS stays up while the snippet is fixed
- Boot order updated: blocklist/local-records init now happens before config generation so the validator sees all include targets
- Web UI: added an "Overlay Files" section in the Advanced tab with file-presence status and a fallback banner

## [1.24.2-ha36] - 2026/05/22

- Add EDNS Client Subnet (ECS) toggle in Security & Privacy tab (issue #18)
- When enabled, the `subnetcache` module is loaded ahead of `validator`/`iterator` and ECS is forwarded for all zones (`client-subnet-zone: "."`) with privacy-preserving defaults: IPv4 truncated to /24, IPv6 to /56
- Note: unbound stays on 1.24.2 from Alpine 3.23; upstream 1.25.1 will land once it reaches the stable Alpine branch

## [1.24.2-ha35] - 2026/05/03

- Fix Query Log tab showing garbage rows from non-query `info:` lines (issue #17)
- Tighten log parser: validate client as IPv4/IPv6, require trailing dot on domain, restrict class to IN/CH/HS/ANY/NONE
- Split `log-replies` into its own setting; previously it was forced on whenever `log_queries` was enabled, causing every lookup to appear twice
- Add "Clear Log" button in Query Log tab (POST `/api/query-log/clear`)

## [1.24.2-ha34] - 2026/04/30

- Diagnostics for "SSL handshake failed" on Save & Apply (issue #13)
- Surface stderr from `unbound-control` in error messages so OpenSSL/TLS details are no longer dropped
- Retry `unbound-control reload` once on transient failures to cover control-channel races

## [1.24.2-ha33] - 2026/04/29

- Fix dashboard showing "0" prefetches and "N/A" threads in multi-threaded mode (issue #16)
- Read prefetch counter from `total.num.prefetch` instead of non-existent `num.prefetch`
- Derive thread count by counting `threadX.num.queries` keys since unbound does not emit `num.threads`

## [1.24.2-ha32] - 2026/04/20

- Fix "Permission denied" crash on startup caused by runtime chown/chmod failing in HA containers
- Fix autotrust file (`/var/lib/unbound/root.key`) permission denied (issue #14)
- Fix query log permission denied in custom config mode (issue #7)
- Set world-writable permissions on `/var/lib/unbound` at build time instead of runtime
- Use umask trick for query log creation to avoid needing CAP_CHOWN

### Recovery guide (if stuck on ha29-ha31)

If your addon crashes on startup with `chown: Permission denied` or `chmod: Permission denied`
and you can't update because DNS is down, follow these steps:

```bash
# 1. Patch the broken container to get DNS back
DOCKER_ID=$(docker ps -a --filter "name=unbound" --format "{{.ID}}")
docker cp $DOCKER_ID:/run.sh /tmp/run.sh
sed -i '/chown/d;/chmod/d' /tmp/run.sh
docker cp /tmp/run.sh $DOCKER_ID:/run.sh
docker commit $DOCKER_ID ghcr.io/fenio/unbound-amd64:1.24.2-ha31
ha apps restart 6a5ae1ea_unbound

# 2. Temporarily switch DNS so HA supervisor sees internet connectivity
#    (replace address/gateway with your actual values)
ha network update enp1s0 --ipv4-method static --ipv4-address 192.0.2.200/24 --ipv4-gateway 192.0.2.1 --ipv4-nameserver 8.8.8.8

# 3. Wait for supervisor to detect connectivity, then update
sleep 30
ha supervisor repair
ha apps update 6a5ae1ea_unbound

# 4. Revert DNS back to unbound
ha network update enp1s0 --ipv4-method static --ipv4-address 192.0.2.200/24 --ipv4-gateway 192.0.2.1 --ipv4-nameserver 192.0.2.200
```

Note: Replace `amd64` with `aarch64` if on ARM (e.g., Raspberry Pi). Replace the IP
address, gateway, and addon slug with your actual values.

## [1.24.2-ha28] - 2026/03/19

- Fix dark theme colors to match Home Assistant's native dark palette
- Fix tooltip positioning: open downward to prevent clipping at viewport edges
- Fix restart badge layout crowding the tooltip icon on Threads row

## [1.24.2-ha27] - 2026/03/18

- Add new config options: msg-cache-size, rrset-cache-size, neg-cache-size, cache-max-negative-ttl, serve-expired, serve-expired-ttl, aggressive-nsec, edns-buffer-size, minimal-responses, use-caps-for-id
- Split Settings tab into dedicated Network, Performance, Cache, Security, and Advanced tabs
- Add tooltips with descriptions to all settings
- Redesign Overview dashboard: hero cards, compact server info bar, donut charts for query types and response codes, non-zero-only memory display
- Add toast notifications for settings save/reset feedback
- Trim translations/en.yaml to only HA supervisor UI fields (log_level, ports)

## [1.24.2-ha22] - 2026/02/21

- Fix custom config path: use /config (container mount) instead of /addon_configs (host path). Fixes #4.

## [1.24.2-ha20] - 2026/02/21

- Fix addon_configs path: auto-detect directory with debug logging (try hyphen, underscore, and glob fallback)

## [1.24.2-ha19] - 2026/02/21

- Fix addon_configs path: HOSTNAME uses hyphen but directory uses underscore (376df8b2-unbound vs 376df8b2_unbound)

## [1.24.2-ha18] - 2026/02/21

- Fix addon slug detection: use HOSTNAME env var instead of bashio::addon.slug

## [1.24.2-ha17] - 2026/02/21

- Fix custom config path: detect addon slug dynamically instead of hardcoding

## [1.24.2-ha16] - 2026/02/21

- Extended Overview dashboard with queries/sec, cache misses, avg recursion time, prefetch count
- Add query type breakdown chart (A, AAAA, MX, etc.)
- Add response code breakdown chart (NOERROR, NXDOMAIN, SERVFAIL, etc.)
- Add memory usage stats (rrset cache, message cache, etc.)
- Add security section with unwanted queries/replies counters
- Human-readable uptime format (days/hours/minutes)

## [1.24.2-ha15] - 2026/02/21

- Clean up dead seeding code from run.sh (removed bashio option references)
- Add Docker HEALTHCHECK for DNS query monitoring
- Auto-refresh blocklists every 24 hours in background
- Add DNS-over-TLS forwarding toggle in Settings
- Auto-update root hints on startup

## [1.24.2-ha14] - 2026/02/21

- Switch from Flask dev server to Waitress production WSGI server

## [1.24.2-ha13] - 2026/02/21

- Add `log_level` option to HA addon panel for debugging

## [1.24.2-ha12] - 2026/02/21

- Remove all config options from HA addon panel — addon is fully self-managed
- Move `custom_config` toggle into web UI Settings tab
- Update description and documentation to reflect self-managed architecture

## [1.24.2-ha10] - 2026/02/20

- Add Settings tab to web UI for managing all server configuration
- Move config generation from bash heredoc to Python (`config_gen.py`)
- Settings are persisted in `/data/config.json` and hot-reloaded via `unbound-control`
- First run seeds config from HA addon options automatically
- Invalid config changes are rolled back automatically
- Log addon version at startup

## [1.24.2-ha5] - 2026/02/20

- Replace shell while-loop blocklist parser with single-pass awk

## [1.24.2-ha4] - 2026/02/20

- Fix log rotation `local` keyword outside function

## [1.24.2-ha3] - 2026/02/20

- Add ingress web UI with DNS stats, blocklist/whitelist management, local records, query log, cache controls, and dark mode

## [1.24.2-ha2] - 2026/02/20

- Add custom config file support (`custom_config` option)
- Switch from `config:rw` to `addon_config:rw` for proper isolation

## [1.24.2-ha1] - 2026/01/07

- Fix addon config path

## [1.24.1-ha4] - 2026/01/06

- Unify versioning to {upstream}-ha{revision} format
- Add url field to addon config

## [1.24.1-ha3] - 2025/12/29

- Descriptive names and explanations for options
- Update repository address

## [1.24.1-ha2] - 2025/12/29

- AppArmor profile tuning
- Fix AppArmor permissions for s6-overlay and run.sh

## [1.24.1-ha1] - 2025/12/29

- Initial release
- Unbound recursive DNS resolver
- DNSSEC validation support
- Configurable upstream forwarding servers
- Local DNS records (local-zone/local-data)
- Access control configuration
- Cache TTL configuration
- Fast server selection settings
- AppArmor profile for better security rating
- Use port mapping instead of host network
- Multi-architecture support (amd64, aarch64, armhf, armv7, i386)

## Hardened fork changes

### Security

- Removed world-writable Unbound runtime permissions from Dockerfile.
- Reduced AppArmor profile scope.
- Added config validation before web-triggered reloads.
- Hardened blocklist download handling.
- Added CI checks to reject unsafe chmod and broad AppArmor rules.

### Fixed

- Added Local Records support for A, AAAA, CNAME and PTR records.
- Added visible GUI feedback for validation and reload errors.

### Added

- Added Python tests for config generation and parser/hardening helpers.
- Added hardened CI workflow.
- Added security and hardening documentation.
