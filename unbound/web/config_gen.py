"""Unbound config generation and management.

Standalone module — importable from app.py and runnable as CLI:
    python3 /web/config_gen.py --seed-if-needed
    python3 /web/config_gen.py --generate
"""

import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time

CONFIG_FILE = "/data/config.json"
OPTIONS_FILE = "/data/options.json"
UNBOUND_CONF = "/etc/unbound/unbound.conf"
BLOCKLIST_CONF = "/etc/unbound/blocklist.conf"
LOCAL_RECORDS_CONF = "/etc/unbound/local_records.conf"
STUB_ZONES_FILE = "/data/stub_zones.json"
QUERY_LOG_FILE = "/data/unbound_queries.log"
LOG_MAX_SIZE = 50 * 1024 * 1024  # 50 MB
# Checking and reloading a config with millions of blocked names takes far longer than 10 s.
SLOW_COMMAND_TIMEOUT = 180

# Optional overlay files: user-supplied snippets that augment the generated
# config without forcing them into full custom-config mode. See README.
OVERLAY_FILE = "/config/unbound-overlay.conf"   # injected at end of server: block
EXTRA_FILE = "/config/unbound-extra.conf"       # appended after server: block
OVERLAY_WARNING_FILE = "/data/overlay_warning.txt"

# Schema: key -> {type, default, min?, max?, restart_required?}
CONFIG_SCHEMA = {
    "custom_config": {
        "type": "bool",
        "default": False,
    },
    "access_control": {
        "type": "list",
        "default": ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"],
    },
    "num_threads": {
        "type": "int",
        "default": 2,
        "min": 1,
        "max": 16,
        "restart_required": True,
    },
    "prefetch": {
        "type": "bool",
        "default": True,
    },
    "fast_server_permil": {
        "type": "int",
        "default": 500,
        "min": 0,
        "max": 1000,
    },
    "fast_server_num": {
        "type": "int",
        "default": 5,
        "min": 1,
        "max": 20,
    },
    "prefer_ip4": {
        "type": "bool",
        "default": True,
    },
    "do_ip4": {
        "type": "bool",
        "default": True,
    },
    "do_ip6": {
        "type": "bool",
        "default": False,
    },
    "cache_min_ttl": {
        "type": "int",
        "default": 60,
        "min": 0,
        "max": 86400,
    },
    "cache_max_ttl": {
        "type": "int",
        "default": 86400,
        "min": 60,
        "max": 604800,
    },
    "enable_dnssec": {
        "type": "bool",
        "default": True,
    },
    "qname_minimisation": {
        "type": "bool",
        "default": True,
    },
    "hide_identity": {
        "type": "bool",
        "default": True,
    },
    "hide_version": {
        "type": "bool",
        "default": True,
    },
    "forward_servers": {
        "type": "list",
        "default": [],
    },
    "forward_tls": {
        "type": "bool",
        "default": False,
    },
    # Hybrid mode: resolve recursively (plain port 53) when no forward server answers.
    "forward_first": {
        "type": "bool",
        "default": False,
    },
    # Kept only so old exports and config.json files stay valid. The app option
    # log_level decides the effective value (see effective_verbosity).
    "verbosity": {
        "type": "int",
        "default": 1,
        "min": 0,
        "max": 5,
    },
    "log_queries": {
        "type": "bool",
        "default": False,
    },
    "log_replies": {
        "type": "bool",
        "default": False,
    },
    # Cache sizing
    "msg_cache_size": {
        "type": "int",
        "default": 4,
        "min": 1,
        "max": 512,
    },
    "rrset_cache_size": {
        "type": "int",
        "default": 8,
        "min": 1,
        "max": 512,
    },
    "neg_cache_size": {
        "type": "int",
        "default": 1,
        "min": 1,
        "max": 128,
    },
    "cache_max_negative_ttl": {
        "type": "int",
        "default": 3600,
        "min": 0,
        "max": 86400,
    },
    # Serve expired
    "serve_expired": {
        "type": "bool",
        "default": False,
    },
    "serve_expired_ttl": {
        "type": "int",
        "default": 86400,
        "min": 0,
        "max": 604800,
    },
    # Aggressive NSEC
    "aggressive_nsec": {
        "type": "bool",
        "default": True,
    },
    # Performance
    "edns_buffer_size": {
        "type": "int",
        "default": 1232,
        "min": 512,
        "max": 4096,
    },
    "minimal_responses": {
        "type": "bool",
        "default": True,
    },
    # Security
    "use_caps_for_id": {
        "type": "bool",
        "default": False,
    },
    # Hardening / abuse protection. 0 turns a limit off.
    "ratelimit": {
        "type": "int",
        "default": 0,
        "min": 0,
        "max": 1000000,
    },
    "ip_ratelimit": {
        "type": "int",
        "default": 0,
        "min": 0,
        "max": 1000000,
    },
    "deny_any": {
        "type": "bool",
        "default": False,
    },
    "harden_large_queries": {
        "type": "bool",
        "default": True,
    },
    "harden_short_bufsize": {
        "type": "bool",
        "default": True,
    },
    "unwanted_reply_threshold": {
        "type": "int",
        "default": 10000000,
        "min": 0,
        "max": 1000000000,
    },
    # DNS rebinding protection: strip private addresses from answers of public names.
    "private_address_protection": {
        "type": "bool",
        "default": False,
    },
    # Also listen on all IPv6 addresses (needs IPv6 in the app's container network).
    "listen_ipv6": {
        "type": "bool",
        "default": False,
        "restart_required": True,
    },
    # Expert setting: bigger blocklists need much more memory and reload time.
    "allow_large_blocklists": {
        "type": "bool",
        "default": False,
    },
    # EDNS Client Subnet (ECS) — forward client subnet info to authoritative
    # servers so CDNs can pick a geographically appropriate edge.
    "enable_ecs": {
        "type": "bool",
        "default": False,
    },
    # Local-only names: Unbound answers them itself (NXDOMAIN when there is no local
    # record) and never sends them to the forward servers or the root servers.
    # .local belongs to multicast DNS (RFC 6762); the others are used for home networks.
    "local_names_local": {
        "type": "bool",
        "default": True,
    },
    "local_names_home_arpa": {
        "type": "bool",
        "default": False,
    },
    "local_names_lan": {
        "type": "bool",
        "default": False,
    },
    "local_names_home": {
        "type": "bool",
        "default": False,
    },
}

# Config key -> top-level name kept local when the switch is on.
LOCAL_NAME_SWITCHES = {
    "local_names_local": "local",
    "local_names_home_arpa": "home.arpa",
    "local_names_lan": "lan",
    "local_names_home": "home",
}

# App option log_level (config.yaml) -> Unbound verbosity and Python logging level.
# Unbound prints warnings and errors at every verbosity; 0 = only those, 1 = operational
# information, 2 = detailed operational information, 4 = algorithm level. 3 (one line per
# query) and 5 (client identification) are not offered.
LOG_LEVELS = {
    "fatal": (0, "CRITICAL"),
    "error": (0, "ERROR"),
    "warning": (0, "WARNING"),
    "notice": (1, "INFO"),
    "info": (1, "INFO"),
    "debug": (2, "DEBUG"),
    "trace": (4, "DEBUG"),
}
DEFAULT_LOG_LEVEL = "info"


def app_log_level():
    """The app option log_level, passed on by run.sh as LOG_LEVEL (default: info)."""
    level = os.environ.get("LOG_LEVEL", "").strip().lower()
    return level if level in LOG_LEVELS else DEFAULT_LOG_LEVEL


def effective_verbosity():
    """Unbound verbosity for the current log_level."""
    return LOG_LEVELS[app_log_level()][0]


def python_log_level(helper=False):
    """Python logging level name for the current log_level.

    helper=True is for the one-shot calls from run.sh (--write-blocklist and
    --write-local-records): their stderr goes straight to the app log, so at the default
    level they stay at WARNING as before and only debug/trace make them chattier.
    """
    name = LOG_LEVELS[app_log_level()][1]
    if helper and name == "INFO":
        return "WARNING"
    return name


_ZONE_NAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-z0-9_-]{1,63}(?<!-)(\.(?!-)[a-z0-9_-]{1,63}(?<!-))*$"
)


# forward-addr: IP (or name), optionally "@port" and "#tls-auth-name"; no whitespace, quotes or
# line breaks, so an entry can never turn into another unbound.conf directive.
_FORWARD_ADDR_RE = re.compile(
    r"^[A-Za-z0-9._:\[\]-]+(@\d{1,5})?(#[A-Za-z0-9._-]+)?$"
)


def check_access_control_entry(value):
    """Return an error text for an invalid access-control network, else None."""
    if not isinstance(value, str):
        return "expected a string"
    try:
        ipaddress.ip_network(value.strip(), strict=False)
    except ValueError:
        return f"invalid network {value!r}: expected an IP or CIDR such as 192.168.0.0/16"
    return None


def check_forward_server(value):
    """Return an error text for an invalid forward server, else None."""
    if not isinstance(value, str) or not _FORWARD_ADDR_RE.match(value.strip()):
        return (f"invalid forward server {value!r}: expected IP[@port][#tls-name], "
                "e.g. 1.1.1.1@853#cloudflare-dns.com")
    port = value.strip().partition("@")[2].partition("#")[0]
    if port and not 1 <= int(port) <= 65535:
        return f"invalid forward server {value!r}: port must be 1-65535"
    return None


def forward_tls_warning(config):
    """Note for forward servers without a TLS name while DoT is on, else ''."""
    if not config.get("forward_tls") or not config.get("forward_servers"):
        return ""
    if all("#" in str(s) for s in config["forward_servers"]):
        return ""
    return ("DNS-over-TLS is on but not every forward server has a #hostname "
            "(e.g. 1.1.1.1@853#cloudflare-dns.com): the connection is encrypted, "
            "but the server certificate is not verified.")


def _parse_ip(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def check_stub_zone(name, addr):
    """Validate a stub zone without raising.

    name: a DNS zone such as "home.lan" or "178.168.192.in-addr.arpa".
    addr: an IPv4/IPv6 address, optionally with "@port" (unbound syntax, not ":port").
    Returns (name, addr, None) in the form written to unbound.conf, or
    (None, None, message) with a fixed message meant for the user.
    """
    name = str(name).strip().lower().rstrip(".")
    if not _ZONE_NAME_RE.match(name):
        return None, None, "invalid zone name"
    addr = str(addr).strip()
    ip_part, sep, port_part = addr.partition("@")
    ip = _parse_ip(ip_part)
    if ip is None:
        if ip_part.count(":") == 1 and not sep:
            return None, None, "invalid address: use IP@port (e.g. 192.168.1.1@53), not IP:port"
        return None, None, "invalid address: expected an IP address, optionally with @port"
    if sep:
        if not port_part.isdigit() or not 1 <= int(port_part) <= 65535:
            return None, None, "invalid port: expected 1-65535 after @"
        return name, f"{ip}@{int(port_part)}", None
    return name, str(ip), None


def normalize_stub_zone(name, addr):
    """Like check_stub_zone, but returns (name, addr) and raises ValueError."""
    name, addr, error = check_stub_zone(name, addr)
    if error:
        raise ValueError(error)
    return name, addr


def subprocess_error(cmd, exc):
    """Fixed, user-facing text for a failed subprocess call.

    Exception text is only logged, never returned to API clients.
    """
    print(f"{cmd}: {exc!r}", file=sys.stderr)
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"{cmd} timed out"
    return f"{cmd} could not be run"


def _defaults():
    """Return a dict of all schema defaults."""
    return {k: v["default"] for k, v in CONFIG_SCHEMA.items()}


def load_config():
    """Load config from disk, merging schema defaults for missing keys."""
    config = _defaults()
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            stored = json.load(f)
        config.update(stored)
    # Shown in the web UI as the effective value; the app option decides.
    config["verbosity"] = effective_verbosity()
    return config


def save_config(config):
    """Write config to disk."""
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)


def validate_config(config):
    """Validate config values against schema. Returns list of error strings."""
    errors = []
    for key, schema in CONFIG_SCHEMA.items():
        if key not in config:
            continue
        val = config[key]
        stype = schema["type"]

        if stype == "bool":
            if not isinstance(val, bool):
                errors.append(f"{key}: expected bool, got {type(val).__name__}")
        elif stype == "int":
            if not isinstance(val, int) or isinstance(val, bool):
                errors.append(f"{key}: expected int, got {type(val).__name__}")
            else:
                if "min" in schema and val < schema["min"]:
                    errors.append(f"{key}: minimum is {schema['min']}, got {val}")
                if "max" in schema and val > schema["max"]:
                    errors.append(f"{key}: maximum is {schema['max']}, got {val}")
        elif stype == "list":
            if not isinstance(val, list):
                errors.append(f"{key}: expected list, got {type(val).__name__}")
            elif key == "access_control":
                errors.extend(f"{key}: {e}" for e in map(check_access_control_entry, val) if e)
            elif key == "forward_servers":
                errors.extend(f"{key}: {e}" for e in map(check_forward_server, val) if e)

    return errors


def seed_from_options():
    """Seed config.json from options.json if config.json doesn't exist."""
    if os.path.exists(CONFIG_FILE):
        return

    config = _defaults()

    if os.path.exists(OPTIONS_FILE):
        with open(OPTIONS_FILE, "r") as f:
            options = json.load(f)

        # Map options keys to config keys (they use the same names)
        for key in CONFIG_SCHEMA:
            if key in options:
                config[key] = options[key]

    save_config(config)


def _bool_to_yesno(val):
    return "yes" if val else "no"


def _overlay_present(path):
    """True if path exists and contains non-whitespace content."""
    if not os.path.exists(path):
        return False
    try:
        with open(path, "r") as f:
            return bool(f.read().strip())
    except OSError:
        return False


def overlay_files_present():
    """True if either overlay file exists with non-empty content."""
    return _overlay_present(OVERLAY_FILE) or _overlay_present(EXTRA_FILE)


def write_overlay_warning(text):
    """Persist a banner message about overlay fallback."""
    try:
        with open(OVERLAY_WARNING_FILE, "w") as f:
            f.write(text)
    except OSError:
        pass


def clear_overlay_warning():
    """Remove the overlay warning file if present."""
    try:
        os.unlink(OVERLAY_WARNING_FILE)
    except FileNotFoundError:
        pass
    except OSError:
        pass


PRIVATE_ADDRESS_RANGES = (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
    "fd00::/8", "fe80::/10",
)


def load_stub_zones():
    """Return the valid saved stub zones as (name, addr); invalid entries are skipped."""
    zones = []
    if not os.path.exists(STUB_ZONES_FILE):
        return zones
    try:
        with open(STUB_ZONES_FILE, "r") as f:
            saved = json.load(f)
    except (json.JSONDecodeError, OSError):
        return zones
    for sz in saved:
        # Entries saved before input validation existed may be invalid; skip them
        # instead of producing a config that never starts.
        try:
            zones.append(normalize_stub_zone(sz.get("name", ""), sz.get("addr", "")))
        except (ValueError, AttributeError) as e:
            print(f"Skipping invalid stub zone {sz!r}: {e}", file=sys.stderr)
    return zones


def local_names_lines(config):
    """local-zone lines for the names kept local, with an exception for stub zones.

    A "static" zone answers every name below it from local data (NXDOMAIN when there is
    none), before any stub or forward zone is looked at. Stub zones below a local name
    would stop working, so each of them gets its own more specific "transparent" zone
    (transparent = answer from local data if present, otherwise resolve normally).
    Local records written to local_records.conf bring their own zones the same way.
    """
    names = [name for key, name in LOCAL_NAME_SWITCHES.items() if config.get(key, False)]
    if not names:
        return []
    stubs = [zone for zone, _addr in load_stub_zones()]
    lines = []
    for name in names:
        # A stub zone for the name itself replaces the static zone.
        kind = "transparent" if name in stubs else "static"
        lines.append(f'    local-zone: "{name}." {kind}')
    for zone in dict.fromkeys(stubs):
        if any(zone.endswith("." + n) for n in names):
            lines.append(f'    local-zone: "{zone}." transparent')
    return lines


def generate_unbound_conf(config, include_overlays=True):
    """Generate unbound.conf content from config dict.

    When include_overlays=True (default), emit include: directives for the
    optional /config/unbound-overlay.conf and /config/unbound-extra.conf files
    if they exist. Set False to produce a config that ignores overlays — used
    as a fallback when overlays fail unbound-checkconf.
    """
    # Log rotation
    log_file = ""
    if config.get("log_queries") or config.get("log_replies"):
        log_file = QUERY_LOG_FILE
        if os.path.exists(log_file):
            try:
                size = os.path.getsize(log_file)
                if size > LOG_MAX_SIZE:
                    # Truncate in place: a new file would lose the unbound group.
                    shutil.copyfile(log_file, log_file + ".old")
                    open(log_file, "w").close()
            except OSError:
                pass

    lines = []
    lines.append("server:")
    lines.append("    # Daemon settings")
    lines.append("    do-daemonize: no")
    lines.append('    username: "unbound"')
    lines.append('    chroot: ""')
    lines.append("")
    lines.append("    # Network settings")
    lines.append("    interface: 0.0.0.0")
    if config.get("listen_ipv6", False):
        lines.append("    interface: ::0")
    lines.append("    port: 53")
    lines.append(f"    do-ip4: {_bool_to_yesno(config['do_ip4'])}")
    lines.append(f"    do-ip6: {_bool_to_yesno(config['do_ip6'])}")
    lines.append(f"    prefer-ip4: {_bool_to_yesno(config['prefer_ip4'])}")
    lines.append("    do-udp: yes")
    lines.append("    do-tcp: yes")
    lines.append("    do-not-query-localhost: no")
    lines.append("")
    lines.append("    # Performance settings")
    lines.append(f"    num-threads: {config['num_threads']}")
    lines.append(f"    prefetch: {_bool_to_yesno(config['prefetch'])}")
    lines.append(f"    fast-server-permil: {config['fast_server_permil']}")
    lines.append(f"    fast-server-num: {config['fast_server_num']}")
    lines.append(f"    edns-buffer-size: {config.get('edns_buffer_size', 1232)}")
    lines.append(f"    minimal-responses: {_bool_to_yesno(config.get('minimal_responses', True))}")
    lines.append("    msg-cache-slabs: 4")
    lines.append("    rrset-cache-slabs: 4")
    lines.append("    infra-cache-slabs: 4")
    lines.append("    key-cache-slabs: 4")
    lines.append("")
    lines.append("    # Cache settings")
    lines.append(f"    msg-cache-size: {config.get('msg_cache_size', 4)}m")
    lines.append(f"    rrset-cache-size: {config.get('rrset_cache_size', 8)}m")
    lines.append(f"    neg-cache-size: {config.get('neg_cache_size', 1)}m")
    lines.append(f"    cache-min-ttl: {config['cache_min_ttl']}")
    lines.append(f"    cache-max-ttl: {config['cache_max_ttl']}")
    lines.append(f"    cache-max-negative-ttl: {config.get('cache_max_negative_ttl', 3600)}")
    lines.append(f"    serve-expired: {_bool_to_yesno(config.get('serve_expired', False))}")
    lines.append(f"    serve-expired-ttl: {config.get('serve_expired_ttl', 86400)}")
    lines.append(f"    aggressive-nsec: {_bool_to_yesno(config.get('aggressive_nsec', True))}")
    lines.append("")
    lines.append("    # Privacy settings")
    lines.append(f"    qname-minimisation: {_bool_to_yesno(config['qname_minimisation'])}")
    lines.append(f"    hide-identity: {_bool_to_yesno(config['hide_identity'])}")
    lines.append(f"    hide-version: {_bool_to_yesno(config['hide_version'])}")
    lines.append(f"    use-caps-for-id: {_bool_to_yesno(config.get('use_caps_for_id', False))}")
    lines.append("")
    lines.append("    # Root hints for recursive resolution")
    lines.append('    root-hints: "/etc/unbound/root.hints"')
    lines.append("")
    lines.append("    # Trust anchor for DNSSEC")
    lines.append('    auto-trust-anchor-file: "/var/lib/unbound/root.key"')
    lines.append("")
    lines.append("    # Hardening")
    lines.append("    harden-glue: yes")
    lines.append("    harden-dnssec-stripped: yes")
    lines.append("    harden-referral-path: yes")
    lines.append("    harden-algo-downgrade: yes")
    lines.append("    harden-below-nxdomain: yes")
    lines.append(f"    harden-large-queries: {_bool_to_yesno(config.get('harden_large_queries', True))}")
    lines.append(f"    harden-short-bufsize: {_bool_to_yesno(config.get('harden_short_bufsize', True))}")
    lines.append(f"    deny-any: {_bool_to_yesno(config.get('deny_any', False))}")
    lines.append(f"    unwanted-reply-threshold: {config.get('unwanted_reply_threshold', 10000000)}")
    lines.append(f"    ratelimit: {config.get('ratelimit', 0)}")
    lines.append(f"    ip-ratelimit: {config.get('ip_ratelimit', 0)}")
    if config.get("private_address_protection", False):
        for rng in PRIVATE_ADDRESS_RANGES:
            lines.append(f"    private-address: {rng}")
        # Stub zones are meant to answer with private addresses.
        for name, _addr in load_stub_zones():
            lines.append(f'    private-domain: "{name}"')
    # Required for DoT: unbound does not auto-discover system CAs. Always set,
    # because "unbound-control reload" does not load a bundle that was missing at
    # start, so switching DoT on in the web UI failed until the app was restarted.
    lines.append('    tls-cert-bundle: "/etc/ssl/cert.pem"')
    lines.append("")
    lines.append("    # Statistics")
    lines.append("    extended-statistics: yes")
    lines.append("")
    lines.append("    # Log settings")
    # The app option log_level decides the verbosity; the stored value is ignored.
    lines.append(f"    verbosity: {effective_verbosity()}")
    if not log_file:
        # Readable time for the app log. With a log file the time stays a Unix timestamp:
        # the query log parser in app.py needs it.
        lines.append("    log-time-ascii: yes")
        lines.append("    log-time-iso: yes")
    lines.append(f'    logfile: "{log_file}"')
    lines.append(f"    log-queries: {_bool_to_yesno(config['log_queries'])}")
    lines.append(f"    log-replies: {_bool_to_yesno(config.get('log_replies', False))}")
    lines.append("    log-servfail: yes")
    lines.append("")
    local_zone_lines = local_names_lines(config)
    if local_zone_lines:
        lines.append("    # Names that stay local (not sent to the forward or root servers)")
        lines.extend(local_zone_lines)
        lines.append("")
    lines.append("    # Include blocklist and local records")
    lines.append(f'    include: "{BLOCKLIST_CONF}"')
    lines.append(f'    include: "{LOCAL_RECORDS_CONF}"')

    # Access control
    for network in config.get("access_control", []):
        lines.append(f"    access-control: {network} allow")

    # Module config: subnetcache (ECS) must come before validator.
    # Default (DNSSEC on, ECS off) is "validator iterator" — leave implicit.
    ecs_on = config.get("enable_ecs", False)
    dnssec_on = config.get("enable_dnssec", True)
    if ecs_on or not dnssec_on:
        modules = []
        if ecs_on:
            modules.append("subnetcache")
        if dnssec_on:
            modules.append("validator")
        modules.append("iterator")
        lines.append("")
        lines.append(f'    module-config: "{" ".join(modules)}"')

    if dnssec_on:
        lines.append("")
        lines.append("    # DNSSEC validation")
        lines.append("    val-clean-additional: yes")

    if ecs_on:
        lines.append("")
        lines.append("    # EDNS Client Subnet")
        lines.append('    client-subnet-zone: "."')
        lines.append("    max-client-subnet-ipv4: 24")
        lines.append("    max-client-subnet-ipv6: 56")

    # User overlay — last in server: block so user-set scalars override the
    # generated ones (unbound keeps the last occurrence within a section).
    if include_overlays and _overlay_present(OVERLAY_FILE):
        lines.append("")
        lines.append("    # User overlay (unbound-overlay.conf)")
        lines.append(f'    include: "{OVERLAY_FILE}"')

    # Remote control
    lines.append("")
    lines.append("remote-control:")
    lines.append("    control-enable: yes")
    lines.append("    control-interface: 127.0.0.1")
    lines.append('    server-key-file: "/etc/unbound/unbound_server.key"')
    lines.append('    server-cert-file: "/etc/unbound/unbound_server.pem"')
    lines.append('    control-key-file: "/etc/unbound/unbound_control.key"')
    lines.append('    control-cert-file: "/etc/unbound/unbound_control.pem"')

    # Forward zone
    forward_servers = config.get("forward_servers", [])
    if forward_servers:
        lines.append("")
        lines.append("forward-zone:")
        lines.append('    name: "."')
        lines.append(f"    forward-tls-upstream: {_bool_to_yesno(config.get('forward_tls', False))}")
        lines.append(f"    forward-first: {_bool_to_yesno(config.get('forward_first', False))}")
        for server in forward_servers:
            lines.append(f"    forward-addr: {server}")

    # Stub zones
    for name, addr in load_stub_zones():
        lines.append("")
        lines.append("stub-zone:")
        lines.append(f'    name: "{name}"')
        lines.append(f"    stub-addr: {addr}")

    # User extra sections (stub-zone/forward-zone/auth-zone/view/python …)
    if include_overlays and _overlay_present(EXTRA_FILE):
        lines.append("")
        lines.append("# User extra sections (unbound-extra.conf)")
        lines.append(f'include: "{EXTRA_FILE}"')

    lines.append("")
    return "\n".join(lines)


def write_unbound_conf(include_overlays=True):
    """Load config, generate conf, write to disk."""
    config = load_config()
    content = generate_unbound_conf(config, include_overlays=include_overlays)
    with open(UNBOUND_CONF, "w") as f:
        f.write(content)


def check_conf():
    """Run unbound-checkconf. Returns (ok, output)."""
    try:
        result = subprocess.run(
            ["unbound-checkconf", UNBOUND_CONF],
            capture_output=True, text=True, timeout=SLOW_COMMAND_TIMEOUT,
        )
        output = (result.stdout + result.stderr).strip()
        return result.returncode == 0, output
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return False, subprocess_error("unbound-checkconf", e)


def write_and_validate(config):
    """Generate unbound.conf with overlays, fall back to no-overlay on failure.

    Returns (ok, message). On success, message is "" (overlay clean) or a
    fallback notice (overlay dropped). On failure, message is the checkconf
    error. Side effect: writes/clears OVERLAY_WARNING_FILE accordingly.
    """
    content = generate_unbound_conf(config, include_overlays=True)
    with open(UNBOUND_CONF, "w") as f:
        f.write(content)

    ok, output = check_conf()
    if ok:
        clear_overlay_warning()
        return True, ""

    if not overlay_files_present():
        return False, output

    # Retry without overlays
    content_no = generate_unbound_conf(config, include_overlays=False)
    with open(UNBOUND_CONF, "w") as f:
        f.write(content_no)

    ok2, output2 = check_conf()
    if not ok2:
        return False, output2

    warning = (
        "Overlay disabled — unbound-checkconf rejected the combined config. "
        "Fix unbound-overlay.conf or unbound-extra.conf and reload.\n\n"
        + output
    )
    write_overlay_warning(warning)
    return True, warning


# Settings whose change cannot make a cached answer wrong. Everything else, including every
# future key, clears the DNS cache on save.
CACHE_SAFE_KEYS = frozenset({
    "prefetch", "fast_server_permil", "fast_server_num", "serve_expired", "serve_expired_ttl",
    "log_queries", "log_replies", "verbosity", "access_control", "hide_identity",
    "hide_version", "deny_any", "ratelimit", "ip_ratelimit", "unwanted_reply_threshold",
    "harden_large_queries", "harden_short_bufsize", "minimal_responses", "local_names_local",
    "local_names_home_arpa", "local_names_lan", "local_names_home", "allow_large_blocklists",
    "do_ip4", "do_ip6", "prefer_ip4",
})

# True after a reload that did not succeed: Unbound may still run an older config than the
# one on disk, so the next reload must not keep the cache. Only a successful reload clears it.
last_reload_failed = False


def _zone_sections(conf):
    """The forward-zone and stub-zone sections of a generated unbound.conf."""
    lines = []
    inside = False
    for line in conf.split("\n"):
        if line and not line[0].isspace() and not line.startswith("#"):
            inside = line.startswith(("forward-zone:", "stub-zone:"))
        if inside and line.strip() and not line.startswith("#"):
            lines.append(line)
    return lines


def can_keep_cache(old_config, new_config, old_conf, new_conf):
    """True only if reloading with the new config may safely keep the DNS cache."""
    if old_conf is None or last_reload_failed:
        return False
    for key in set(old_config) | set(new_config):
        if old_config.get(key) != new_config.get(key) and key not in CACHE_SAFE_KEYS:
            return False
    if old_config.get("custom_config") or new_config.get("custom_config"):
        return False
    # The app cannot know what changed inside the user's overlay and extra files.
    if overlay_files_present():
        return False
    if f'include: "{OVERLAY_FILE}"' in old_conf or f'include: "{EXTRA_FILE}"' in old_conf:
        return False
    return _zone_sections(old_conf) == _zone_sections(new_conf)


def reset_stats_clock():
    """Restart unbound's time.elapsed after a successful reload.

    A reload sets the query counters to zero but not their time base. "unbound-control stats"
    (the resetting variant) does that, so time.elapsed matches the counters again. A failure
    only leaves the queries-per-second figure too low, so it is logged and ignored.
    """
    try:
        subprocess.run(["unbound-control", "stats"], capture_output=True, text=True, timeout=30)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        subprocess_error("unbound-control", e)


def _reload_unbound(keep_cache=False):
    """Tell unbound to reload its config. Returns (ok, output, cache_kept).

    Retries once on failure to cover transient control-channel TLS handshake
    races (issue #13). The retry is always a plain reload.
    """
    global last_reload_failed
    commands = ("reload_keep_cache" if keep_cache else "reload", "reload")
    last_output = ""
    for attempt, command in enumerate(commands):
        try:
            result = subprocess.run(
                ["unbound-control", command],
                capture_output=True, text=True, timeout=SLOW_COMMAND_TIMEOUT,
            )
            last_output = (result.stdout + result.stderr).strip()
            if result.returncode == 0:
                last_reload_failed = False
                reset_stats_clock()
                return True, last_output, command == "reload_keep_cache"
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            last_output = subprocess_error("unbound-control", e)
        if attempt == 0:
            time.sleep(0.5)
    last_reload_failed = True
    return False, last_output, False


def apply_config(new_config, keep_cache=False):
    """Full pipeline: validate, save, generate, checkconf, rollback on failure, reload.

    keep_cache=True keeps the DNS cache if can_keep_cache() allows it.

    Returns dict with keys: ok, message, restart_required (and cache_kept after a
    successful reload).
    """
    errors = validate_config(new_config)
    if errors:
        return {"ok": False, "message": "Validation failed: " + "; ".join(errors)}

    # Check if num_threads changed (requires restart)
    old_config = load_config()
    restart_keys = [k for k, v in CONFIG_SCHEMA.items() if v.get("restart_required")]
    restart_required = any(old_config.get(k) != new_config.get(k) for k in restart_keys)

    # Backup current conf
    backup = None
    if os.path.exists(UNBOUND_CONF):
        with open(UNBOUND_CONF, "r") as f:
            backup = f.read()

    # Save config first so write_and_validate sees the new values
    save_config(new_config)

    # Ensure include files exist (they may not if app started in custom config mode)
    for inc in (BLOCKLIST_CONF, LOCAL_RECORDS_CONF):
        if not os.path.exists(inc):
            open(inc, "w").close()

    # Generate + validate, with overlay fallback
    ok, output = write_and_validate(new_config)
    if not ok:
        # Rollback unbound.conf and stored config
        if backup is not None:
            with open(UNBOUND_CONF, "w") as f:
                f.write(backup)
        save_config(old_config)
        return {"ok": False, "message": f"Config check failed: {output}"}

    overlay_dropped = bool(output)

    # Reload unbound
    if keep_cache:
        with open(UNBOUND_CONF, "r") as f:
            keep_cache = can_keep_cache(old_config, new_config, backup, f.read())
    reload_ok, reload_msg, cache_kept = _reload_unbound(keep_cache)
    if not reload_ok:
        msg = f"Config saved but reload failed: {reload_msg}"
        if restart_required:
            msg += " (app restart required for this change)"
        return {"ok": True, "reload_ok": False, "message": msg, "restart_required": restart_required}

    msg = "Configuration applied successfully."
    tls_warning = forward_tls_warning(new_config)
    if tls_warning:
        msg += " Note: " + tls_warning
    if restart_required:
        msg = "Configuration saved. App restart required for thread count / IPv6 listener changes to take effect."
    if overlay_dropped:
        msg += " Overlay was disabled — see banner for details."
    msg += " DNS cache kept." if cache_kept else " DNS cache cleared."
    return {"ok": True, "reload_ok": True, "message": msg, "restart_required": restart_required,
            "cache_kept": cache_kept}


if __name__ == "__main__":
    if "--seed-if-needed" in sys.argv:
        seed_from_options()
    elif "--generate" in sys.argv:
        cfg = load_config()
        ok, msg = write_and_validate(cfg)
        if not ok:
            print(f"unbound-checkconf failed: {msg}", file=sys.stderr)
            sys.exit(1)
        if msg:
            print(msg, file=sys.stderr)
    else:
        print("Usage: config_gen.py [--seed-if-needed | --generate]", file=sys.stderr)
        sys.exit(1)
