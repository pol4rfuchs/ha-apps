"""Unbound DNS resolver web UI for Home Assistant ingress."""

import functools
import hashlib
import importlib.util
import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request

# Load config_gen from explicit path in the container, with a local fallback for tests.
_CONFIG_GEN_PATH = "/web/config_gen.py" if os.path.exists("/web/config_gen.py") else os.path.join(os.path.dirname(__file__), "config_gen.py")
_spec = importlib.util.spec_from_file_location("config_gen", _CONFIG_GEN_PATH)
config_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(config_gen)

app = Flask(__name__)

_logger = logging.getLogger("unbound-web")

# Home Assistant Ingress is the only supported entry point: the Supervisor
# proxies authenticated users from 172.30.32.2. The web UI has no login of its
# own, so any other peer (e.g. another container on the app network) is
# rejected. Loopback stays allowed for in-container checks.
_INGRESS_PEERS = frozenset({"172.30.32.2", "127.0.0.1", "::1"})
_rejected_peers = set()


@app.before_request
def ingress_peer_guard():
    """Reject every request that does not come from the Ingress gateway."""
    peer = request.remote_addr or ""
    if peer in _INGRESS_PEERS:
        return None
    if peer not in _rejected_peers and len(_rejected_peers) < 64:
        _rejected_peers.add(peer)
        _logger.warning(
            "Rejected connection from %s: only the Home Assistant Ingress gateway is allowed",
            peer or "unknown peer",
        )
    return "Forbidden", 403

BLOCKLISTS_FILE = "/data/blocklists.json"
BLOCKLIST_STATUS_FILE = "/data/blocklist_status.json"
# Last successful download per blocklist URL, used when a refresh fails.
BLOCKLIST_CACHE_DIR = "/data/blocklist_cache"
BLOCKLIST_CONF = "/etc/unbound/blocklist.conf"
WHITELIST_FILE = "/data/whitelist.json"
LOCAL_RECORDS_FILE = "/data/local_records.json"
STUB_ZONES_FILE = "/data/stub_zones.json"
LOCAL_RECORDS_CONF = "/etc/unbound/local_records.conf"
QUERY_LOG_FILE = "/data/unbound_queries.log"
CUSTOM_CONFIG_WARNING_FILE = "/data/custom_config_warning.txt"
CUSTOM_CONFIG_PATH = "/config/unbound.conf"
OVERLAY_WARNING_FILE = "/data/overlay_warning.txt"
OVERLAY_FILE = "/config/unbound-overlay.conf"
EXTRA_FILE = "/config/unbound-extra.conf"
UNBOUND_CONF = "/etc/unbound/unbound.conf"

_BLOCKLIST_SKIP_DOMAINS = frozenset({
    "localhost", "localhost.localdomain", "local", "broadcasthost",
    "ip6-localhost", "ip6-loopback", "ip6-localnet",
    "ip6-mcastprefix", "ip6-allnodes", "ip6-allrouters", "ip6-allhosts",
})

# Matches unbound query/reply log lines. Both share the first five fields:
#   [1708012345] unbound[1:0] info: 192.168.1.1 example.com. A IN
# Reply lines (log-replies: yes) tack on rcode/rtt/size after the class.
# We anchor strictly enough to skip other info: lines (stats, validation
# failures, keytag generation, etc.) that previously produced garbage rows.
# Web server threads (waitress default: 4). Three open dashboards send up to six requests at
# once, and a long reload or blocklist refresh keeps one thread busy for a while. With fewer
# free threads than simultaneous requests waitress logs "Task queue depth". Idle threads
# only sleep, so this costs a little memory, no CPU.
WEB_THREADS = 8

_LOG_QUERY_RE = re.compile(
    r"\[(\d+)\]\s+unbound\[\d+:\d+\]\s+info:\s+"
    r"(\S+)\s+"                          # client (IP, validated below)
    r"(\S+\.)\s+"                        # domain (must end with a dot)
    r"([A-Z][A-Z0-9]*)\s+"               # RR type
    r"(IN|CH|HS|ANY|NONE)"               # DNS class
    r"(?:\s|$)"
)


DOMAIN_RE = re.compile(
    r"^(?=.{1,253}\.?$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)"
    r"(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?$"
)
ALLOWED_LOCAL_RECORD_TYPES = {"A", "AAAA", "CNAME", "PTR"}
# (bytes per list, blocked names per list and in total, download seconds)
BLOCKLIST_LIMITS = (10 * 1024 * 1024, 500_000, 30)
BLOCKLIST_LIMITS_LARGE = (64 * 1024 * 1024, 3_000_000, 180)
# Blocked names get 0.0.0.0 / :: (like Pi-hole's default NULL mode). REFUSED
# made some clients retry the next DNS server, bypassing the block.
BLOCK_ACTION = "always_null"
SETTINGS_EXPORT_FORMAT = "ha-unbound-settings"
SETTINGS_IMPORT_MAX_BYTES = 2 * 1024 * 1024
# Held by everything that writes config.json or unbound.conf and then reloads. Otherwise a save
# during an import would compare with values that Unbound does not run yet and keep the cache.
_settings_lock = threading.Lock()


def _serialized(view):
    @functools.wraps(view)
    def locked(*args, **kwargs):
        with _settings_lock:
            return view(*args, **kwargs)
    return locked


def blocklist_limits():
    """Return the active (max bytes, max domains, timeout) for blocklists."""
    large = config_gen.load_config().get("allow_large_blocklists") is True
    return BLOCKLIST_LIMITS_LARGE if large else BLOCKLIST_LIMITS


def is_valid_domain(value):
    """Return True for a syntactically valid DNS name."""
    if not isinstance(value, str):
        return False
    value = value.strip().rstrip(".")
    return bool(value) and bool(DOMAIN_RE.match(value))


def validate_blocklist_url(url):
    """Validate external blocklist URL before download/storage."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False, "only http/https blocklist URLs are allowed"
    if not parsed.netloc:
        return False, "blocklist URL has no host"
    if parsed.username or parsed.password:
        return False, "blocklist URLs must not contain credentials"
    return True, None


def fetch_blocklist(url):
    """Fetch blocklist with strict curl limits."""
    ok, error = validate_blocklist_url(url)
    if not ok:
        return None, error
    max_bytes, _max_domains, timeout = blocklist_limits()
    try:
        result = subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--show-error",
                "--silent",
                "--connect-timeout",
                "10",
                "--max-time",
                str(timeout),
                "--max-filesize",
                str(max_bytes),
                "--max-redirs",
                "3",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=timeout + 5,
        )
    except subprocess.TimeoutExpired:
        return None, "download timeout"

    if result.returncode != 0:
        return None, result.stderr.strip() or "curl failed"

    return result.stdout, None


def parse_blocklist_line(line):
    """Parse supported blocklist formats into a normalized domain or None.

    Supported: hosts format ("0.0.0.0 domain"), plain domain lines and the
    domain-only subset of the Adblock/AdGuard syntax ("||domain^"). Adblock
    exceptions ("@@"), rules with modifiers ("$...") and cosmetic/path rules
    cannot be expressed as a DNS block and are skipped.
    """
    line = line.strip()
    if line.startswith("*."):
        # Wildcard format: a blocked zone covers its subdomains anyway.
        line = line[2:]
    if not line or line.startswith(("#", "!", "[")):
        return None
    if line.startswith("||"):
        rule = line[2:]
        if not rule.endswith("^") or "$" in rule:
            return None
        candidate = rule[:-1]
        domain = candidate.strip().lower().rstrip(".")
        if domain in _BLOCKLIST_SKIP_DOMAINS or not is_valid_domain(domain):
            return None
        return domain
    if "#" in line:
        line = line.split("#", 1)[0].strip()
    parts = line.split()
    candidate = None
    if len(parts) == 1:
        candidate = parts[0].removeprefix("*.")
    elif len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1", "::", "::1"):
        candidate = parts[1]
    if not candidate:
        return None
    domain = candidate.strip().lower().rstrip(".")
    if domain in _BLOCKLIST_SKIP_DOMAINS or not is_valid_domain(domain):
        return None
    return domain


def normalize_local_record(record):
    """Normalize and validate local DNS records. Keeps legacy hostname/ip support."""
    hostname = str(record.get("hostname", "")).strip().lower().rstrip(".")
    rtype = str(record.get("type", "A")).upper().strip()
    value = str(record.get("value", record.get("ip", ""))).strip().rstrip(".")
    ttl = record.get("ttl", 300)

    if not is_valid_domain(hostname):
        raise ValueError("invalid hostname")
    if rtype not in ALLOWED_LOCAL_RECORD_TYPES:
        raise ValueError("unsupported record type")

    if rtype == "A":
        ip = ipaddress.ip_address(value)
        if ip.version != 4:
            raise ValueError("A record requires IPv4 address")
    elif rtype == "AAAA":
        ip = ipaddress.ip_address(value)
        if ip.version != 6:
            raise ValueError("AAAA record requires IPv6 address")
    elif rtype in {"CNAME", "PTR"}:
        if not is_valid_domain(value):
            raise ValueError(f"{rtype} record requires valid domain target")

    if isinstance(ttl, bool) or not isinstance(ttl, int):
        raise ValueError("ttl must be integer")
    if ttl < 30 or ttl > 86400:
        raise ValueError("ttl must be between 30 and 86400")

    acme = record.get("allow_acme_challenge", False)
    if not isinstance(acme, bool):
        raise ValueError("allow_acme_challenge must be true or false")

    normalized = {"hostname": hostname, "type": rtype, "value": value, "ttl": ttl}
    if rtype == "A":
        normalized["ip"] = value
    # Only A/AAAA records create a static zone that hides _acme-challenge.<hostname>.
    if acme and rtype in {"A", "AAAA"}:
        normalized["allow_acme_challenge"] = True
    return normalized


# --- JSON helpers ---

def load_blocklists():
    """Load blocklist URLs from persistent storage."""
    if not os.path.exists(BLOCKLISTS_FILE):
        return []
    with open(BLOCKLISTS_FILE, "r") as f:
        return json.load(f)


def save_blocklists(blocklists):
    """Save blocklist URLs to persistent storage."""
    with open(BLOCKLISTS_FILE, "w") as f:
        json.dump(blocklists, f, indent=2)


def load_blocklist_status():
    """Load per-blocklist status (domain count, last refresh, errors)."""
    if not os.path.exists(BLOCKLIST_STATUS_FILE):
        return {}
    with open(BLOCKLIST_STATUS_FILE, "r") as f:
        return json.load(f)


def save_blocklist_status(status):
    """Save per-blocklist status."""
    with open(BLOCKLIST_STATUS_FILE, "w") as f:
        json.dump(status, f, indent=2)


def load_whitelist():
    """Load whitelisted domains."""
    if not os.path.exists(WHITELIST_FILE):
        return []
    with open(WHITELIST_FILE, "r") as f:
        return json.load(f)


def save_whitelist(whitelist):
    """Save whitelisted domains."""
    with open(WHITELIST_FILE, "w") as f:
        json.dump(whitelist, f, indent=2)


def load_stub_zones():
    """Load stub zones."""
    if not os.path.exists(STUB_ZONES_FILE):
        return []
    with open(STUB_ZONES_FILE, "r") as f:
        return json.load(f)


def save_stub_zones(zones):
    """Save stub zones."""
    with open(STUB_ZONES_FILE, "w") as f:
        json.dump(zones, f, indent=2)


def load_local_records():
    """Load local DNS records."""
    if not os.path.exists(LOCAL_RECORDS_FILE):
        return []
    with open(LOCAL_RECORDS_FILE, "r") as f:
        return json.load(f)


def save_local_records(records):
    """Save local DNS records."""
    with open(LOCAL_RECORDS_FILE, "w") as f:
        json.dump(records, f, indent=2)


def split_local_records(records):
    """Return (valid normalized records, skipped raw entries)."""
    valid, skipped = [], []
    for raw in records:
        try:
            valid.append(normalize_local_record(raw))
        except (ValueError, KeyError, AttributeError, TypeError):
            skipped.append(raw)
    return valid, skipped


def write_local_records_conf(records):
    """Write /etc/unbound/local_records.conf from records list."""
    with open(LOCAL_RECORDS_CONF, "w", encoding="utf-8") as f:
        f.write("# Generated local records\n")
        f.write("# Do not edit manually\n\n")
        f.write("server:\n")
        acme_zones = set()
        for raw in records:
            try:
                rec = normalize_local_record(raw)
            except (ValueError, KeyError, AttributeError, TypeError):
                continue
            hostname = rec["hostname"]
            rtype = rec["type"]
            value = rec["value"]
            ttl = rec["ttl"]
            if rec.get("allow_acme_challenge"):
                acme_zones.add(f"_acme-challenge.{hostname}")
            if rtype in {"A", "AAAA"}:
                f.write(f'    local-zone: "{hostname}." static\n')
                f.write(f'    local-data: "{hostname}. {ttl} IN {rtype} {value}"\n')
            elif rtype == "CNAME":
                f.write(f'    local-zone: "{hostname}." transparent\n')
                f.write(f'    local-data: "{hostname}. {ttl} IN CNAME {value}."\n')
            elif rtype == "PTR":
                f.write(f'    local-data-ptr: "{hostname} {value}."\n')
        # A more specific transparent zone lets public DNS answer the certificate challenge.
        for zone in sorted(acme_zones):
            f.write(f'    local-zone: "{zone}." transparent\n')


def parse_query_log(text):
    """Parse unbound query log text into structured dicts.

    With log-queries and log-replies both on, unbound writes two lines per
    query; reply lines carry rcode/time/size after the class. Count each query
    once: use the query lines when there are any, the reply lines otherwise.
    """
    queries = []
    replies = []
    for line in text.split("\n"):
        m = _LOG_QUERY_RE.search(line)
        if not m:
            continue
        client = m.group(2)
        try:
            ipaddress.ip_address(client)
        except ValueError:
            continue
        entry = {
            "timestamp": int(m.group(1)),
            "client": client,
            "domain": m.group(3).rstrip("."),
            "type": m.group(4),
            "class": m.group(5),
        }
        if line[m.end():].strip():
            replies.append(entry)
        else:
            queries.append(entry)
    return queries if queries else replies


# --- Helpers ---


def run_unbound_control(cmd, retries=0):
    """Run an unbound-control command and return (output, ok).

    On success: returns stdout. On failure: returns combined stderr+stdout so
    OpenSSL/TLS diagnostics aren't lost. Set retries>0 to retry transient
    failures (e.g. control-channel races during reload).
    """
    if cmd[0] not in _CONTROL_CACHE_TTL:
        # Anything else may change what the cached read commands report.
        invalidate_control_cache()
    last_err = ""
    for attempt in range(retries + 1):
        try:
            result = subprocess.run(
                ["unbound-control"] + cmd,
                capture_output=True, text=True,
                timeout=config_gen.SLOW_COMMAND_TIMEOUT if cmd[0] == "reload" else 5
            )
            if result.returncode == 0:
                return result.stdout, True
            last_err = (result.stderr.strip() + "\n" + result.stdout.strip()).strip()
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            last_err = config_gen.subprocess_error("unbound-control", e)
        if attempt < retries:
            time.sleep(0.5)
    return last_err or "Unknown error", False




# stats_noreset and dump_infra are read by the dashboard (and dump_infra by the watch loop
# below). Every call starts an unbound-control process, and a slow call (Unbound is busy or
# reloading) keeps a web server thread busy, which is what waitress reports as "Task queue
# depth". So the result is shared for a few seconds, and once there is a result, an expired
# one is still returned at once while a single background refresh runs. Only the very first
# call, or one after the result got too old, waits for unbound-control.
_CONTROL_CACHE_TTL = {"stats_noreset": 3.0, "dump_infra": 20.0}
_CONTROL_FAILURE_TTL = 2.0
_CONTROL_STALE_MAX = 60.0
_control_cache = {}  # command -> (fresh until, output, ok, time of the successful read)
_control_locks = {name: threading.Lock() for name in _CONTROL_CACHE_TTL}


def invalidate_control_cache():
    """Mark cached read results as expired (after reload, flush or a changed configuration).

    The old value stays usable for a moment: the next request returns it and starts one
    refresh, instead of every request waiting for unbound-control while it is busy reloading.
    """
    for name, (_until, output, ok, stored) in list(_control_cache.items()):
        _control_cache[name] = (0.0, output, ok, stored)


def _refresh_control(cmd):
    """Run the command and store the result. The caller holds the lock for the command."""
    name = cmd[0]
    previous = _control_cache.get(name)
    output, ok = run_unbound_control(cmd)
    now = time.monotonic()
    if ok:
        _control_cache[name] = (now + _CONTROL_CACHE_TTL[name], output, True, now)
    elif previous and previous[2] and now - previous[3] < _CONTROL_STALE_MAX:
        # Keep the last good result a little longer instead of showing an error.
        _control_cache[name] = (now + _CONTROL_FAILURE_TTL, previous[1], True, previous[3])
    else:
        _control_cache[name] = (now + _CONTROL_FAILURE_TTL, output, False, now)
    return _control_cache[name][1], _control_cache[name][2]


def _refresh_control_in_background(cmd):
    try:
        _refresh_control(cmd)
    finally:
        _control_locks[cmd[0]].release()


def run_unbound_control_cached(cmd):
    """run_unbound_control for read-only commands, shared for a few seconds."""
    name = cmd[0]
    now = time.monotonic()
    hit = _control_cache.get(name)
    if hit and hit[0] > now:
        return hit[1], hit[2]
    lock = _control_locks[name]
    if hit and hit[2] and now - hit[3] < _CONTROL_STALE_MAX:
        # Expired but recent: answer now, refresh once in the background.
        if lock.acquire(blocking=False):
            threading.Thread(target=_refresh_control_in_background, args=(list(cmd),), daemon=True).start()
        return hit[1], hit[2]
    with lock:
        hit = _control_cache.get(name)
        if hit and hit[0] > time.monotonic():
            return hit[1], hit[2]
        return _refresh_control(cmd)


def validate_unbound_config(path=UNBOUND_CONF):
    """Validate active Unbound config before reload."""
    try:
        result = subprocess.run(
            ["unbound-checkconf", path],
            capture_output=True,
            text=True,
            timeout=config_gen.SLOW_COMMAND_TIMEOUT,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return False, config_gen.subprocess_error("unbound-checkconf", e)

    output = (result.stdout.strip() + "\n" + result.stderr.strip()).strip()
    if result.returncode != 0:
        return False, output or "unbound-checkconf failed"
    return True, output or "unbound-checkconf OK"


def validate_and_reload_unbound(retries=1):
    """Validate config and reload Unbound only if validation succeeds."""
    valid, check_msg = validate_unbound_config()
    if not valid:
        # The files on disk were not loaded: do not keep the cache on the next save.
        config_gen.last_reload_failed = True
        return {
            "ok": False,
            "check_ok": False,
            "reload_ok": False,
            "message": check_msg,
        }

    reload_msg, reload_ok = run_unbound_control(["reload"], retries=retries)
    config_gen.last_reload_failed = not reload_ok
    if reload_ok:
        config_gen.reset_stats_clock()
    return {
        "ok": reload_ok,
        "check_ok": True,
        "reload_ok": reload_ok,
        "message": reload_msg if reload_ok else reload_msg,
    }


def apply_reload_pipeline(action="reload", retries=1):
    """Centralized reload pipeline for all mutating API endpoints."""
    result = validate_and_reload_unbound(retries=retries)
    status_code = 200 if result["ok"] else 400
    payload = {
        "action": action,
        "ok": result["ok"],
        "check_ok": result["check_ok"],
        "reload_ok": result["reload_ok"],
        "message": result["message"],
    }
    return payload, status_code


def merge_reload_result(payload, reload_payload):
    """Merge endpoint response payload with centralized reload result."""
    merged = dict(payload)
    merged["reload"] = reload_payload
    merged["reload_ok"] = reload_payload.get("reload_ok", False)
    merged["check_ok"] = reload_payload.get("check_ok", False)
    merged["message"] = reload_payload.get("message", "")
    return merged


def parse_stats(raw_stats):
    """Parse unbound-control stats output into a structured dict."""
    stats = {}
    for line in raw_stats.strip().split("\n"):
        if "=" in line:
            key, value = line.split("=", 1)
            stats[key.strip()] = value.strip()
    return stats


# --- Routes ---

@app.route("/")
def index():
    """Serve the main dashboard."""
    return render_template("index.html")


@app.route("/api/stats")
def api_stats():
    """Return DNS statistics from unbound-control."""
    raw, ok = run_unbound_control_cached(["stats_noreset"])
    if not ok:
        return jsonify({"error": "Failed to get stats", "detail": raw}), 500

    stats = parse_stats(raw)

    # Unbound in multi-threaded mode emits per-thread keys (threadN.*) plus
    # cumulative total.* keys, and does not emit num.threads — derive it.
    num_threads = sum(
        1 for key in stats
        if key.startswith("thread") and key.endswith(".num.queries")
    )

    total_queries = float(stats.get("total.num.queries", 0))
    cache_hits = float(stats.get("total.num.cachehits", 0))
    cache_miss = float(stats.get("total.num.cachemiss", 0))
    hit_rate = (cache_hits / total_queries * 100) if total_queries > 0 else 0

    # Count blocked domains from blocklist.conf
    blocked_count = 0
    if os.path.exists(BLOCKLIST_CONF):
        with open(BLOCKLIST_CONF, "r") as f:
            blocked_count = sum(1 for line in f if line.rstrip().endswith(" " + BLOCK_ACTION))

    # The counters restart with every reload, time.up does not; time.elapsed does (reset_stats_clock).
    elapsed = float(stats.get("time.elapsed", stats.get("time.up", 0)))
    queries_per_sec = round(total_queries / elapsed, 1) if elapsed > 0 else 0

    # Response codes
    rcodes = {}
    for key, val in stats.items():
        if key.startswith("num.answer.rcode."):
            rcode = key.split(".")[-1]
            count = int(float(val))
            if count > 0:
                rcodes[rcode] = count

    # Query types
    qtypes = {}
    for key, val in stats.items():
        if key.startswith("num.query.type."):
            qtype = key.split(".")[-1]
            count = int(float(val))
            if count > 0:
                qtypes[qtype] = count

    # Memory usage (bytes)
    memory = {}
    for key, val in stats.items():
        if key.startswith("mem."):
            label = key.replace("mem.", "")
            memory[label] = int(float(val))

    return jsonify({
        "total_queries": int(total_queries),
        "cache_hits": int(cache_hits),
        "cache_misses": int(cache_miss),
        "cache_hit_rate": round(hit_rate, 1),
        "blocked_domains": blocked_count,
        "num_threads": num_threads if num_threads > 0 else "N/A",
        "uptime": stats.get("time.up", "N/A"),
        "queries_per_sec": queries_per_sec,
        "recursion_time_avg": stats.get("total.recursion.time.avg", "N/A"),
        "recursion_time_median": stats.get("total.recursion.time.median", "N/A"),
        "prefetch": int(float(stats.get("total.num.prefetch", 0))),
        "unwanted_queries": int(float(stats.get("unwanted.queries", 0))),
        "unwanted_replies": int(float(stats.get("unwanted.replies", 0))),
        "rcodes": rcodes,
        "qtypes": qtypes,
        "memory": memory,
        "raw": stats,
    })


# --- Blocklists ---

@app.route("/api/blocklists")
def api_blocklists_list():
    """List all configured blocklists with per-URL status."""
    urls = load_blocklists()
    status = load_blocklist_status()
    result = []
    for url in urls:
        info = status.get(url, {})
        result.append({
            "url": url,
            "domains": info.get("domains", None),
            "last_refresh": info.get("last_refresh", None),
            "error": info.get("error", None),
        })
    return jsonify(result)


@app.route("/api/blocklists", methods=["POST"])
def api_blocklists_add():
    """Add a new blocklist URL."""
    data = request.get_json()
    if not data or "url" not in data:
        return jsonify({"error": "Missing 'url' field"}), 400

    url = data["url"].strip()
    if not url:
        return jsonify({"error": "URL cannot be empty"}), 400
    ok, error = validate_blocklist_url(url)
    if not ok:
        return jsonify({"error": error}), 400

    blocklists = load_blocklists()
    if url in blocklists:
        return jsonify({"error": "URL already exists"}), 409

    blocklists.append(url)
    save_blocklists(blocklists)
    return jsonify({"status": "added", "url": url}), 201


@app.route("/api/blocklists/<int:idx>", methods=["DELETE"])
def api_blocklists_remove(idx):
    """Remove a blocklist by index."""
    blocklists = load_blocklists()
    if idx < 0 or idx >= len(blocklists):
        return jsonify({"error": "Invalid index"}), 404

    removed = blocklists.pop(idx)
    save_blocklists(blocklists)

    # Clean up status and cached copy for removed URL
    status = load_blocklist_status()
    status.pop(removed, None)
    save_blocklist_status(status)
    _remove_blocklist_cache(removed)

    return jsonify({"status": "removed", "url": removed})


def _blocklist_cache_path(url):
    return os.path.join(BLOCKLIST_CACHE_DIR, hashlib.sha256(url.encode()).hexdigest() + ".txt")


def _save_blocklist_cache(url, text):
    """Keep the last good download; best effort, a failure only loses the fallback."""
    try:
        os.makedirs(BLOCKLIST_CACHE_DIR, exist_ok=True)
        tmp = _blocklist_cache_path(url) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, _blocklist_cache_path(url))
    except OSError:
        _logger.warning("Could not cache blocklist %s", url)


def _load_blocklist_cache(url):
    """Return (text, mtime) of the cached copy, or (None, None)."""
    path = _blocklist_cache_path(url)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read(), os.path.getmtime(path)
    except OSError:
        return None, None


def _remove_blocklist_cache(url):
    try:
        os.unlink(_blocklist_cache_path(url))
    except OSError:
        pass


def _blocked_ancestor(domain, blocked):
    """True if a parent zone of domain is in blocked (blocking covers subdomains)."""
    labels = domain.split(".")
    return any(".".join(labels[i:]) in blocked for i in range(1, len(labels)))


def write_blocklist_conf():
    """Download all blocklists, subtract the whitelist and write BLOCKLIST_CONF.

    Returns (number of blocked domains, list of per-URL errors). The web UI refresh and
    run.sh (at every app start, through --write-blocklist) both use this, so a list
    is parsed the same way in both places (hosts format and plain domain lines).
    """
    blocklists = load_blocklists()
    whitelist = {str(d).strip().lower().rstrip(".") for d in load_whitelist()}
    status = load_blocklist_status()

    all_domains = set()
    errors = []
    max_domains = blocklist_limits()[1]

    for url in blocklists:
        url_domains = set()
        text, error = fetch_blocklist(url)
        if error:
            # Keep blocking with the last good copy instead of dropping the list
            # until the next successful refresh.
            cached, cached_at = _load_blocklist_cache(url)
            if cached is not None:
                error = f"{error} (using cached copy from {time.strftime('%Y-%m-%d %H:%M', time.localtime(cached_at))})"
            errors.append({"url": url, "error": error})
            if cached is None:
                status[url] = {
                    "domains": 0,
                    "last_refresh": time.time(),
                    "error": error,
                }
                continue
            text = cached
        else:
            _save_blocklist_cache(url, text)

        for line in text.split("\n"):
            domain = parse_blocklist_line(line)
            if domain:
                url_domains.add(domain)

        added = len(url_domains - all_domains)
        if len(all_domains) + added > max_domains:
            error = (f"skipped: more than {max_domains} blocked domains in total "
                     "(see Allow very large blocklists)")
            errors.append({"url": url, "error": error})
            status[url] = {"domains": 0, "last_refresh": time.time(), "error": error}
            continue
        all_domains |= url_domains
        status[url] = {
            "domains": len(url_domains),
            "last_refresh": time.time(),
            "error": error,
        }

    save_blocklist_status(status)

    all_domains -= whitelist

    with open(BLOCKLIST_CONF, "w", encoding="utf-8") as f:
        for domain in sorted(all_domains):
            f.write(f'local-zone: "{domain}." {BLOCK_ACTION}\n')
        # A blocked zone covers all its subdomains, so removing the exact name
        # is not enough when a parent is listed: a more specific transparent
        # zone lets the whitelisted name resolve normally again.
        for domain in sorted(whitelist):
            if is_valid_domain(domain) and _blocked_ancestor(domain, all_domains):
                f.write(f'local-zone: "{domain}." transparent\n')

    return len(all_domains), errors


def _do_blocklist_refresh():
    """Core blocklist refresh logic. Returns dict with results."""
    domains_blocked, errors = write_blocklist_conf()

    reload_payload, status_code = apply_reload_pipeline("refresh_blocklists", retries=1)

    payload = {
        "status": "refreshed",
        "domains_blocked": domains_blocked,
        "errors": errors,
    }
    result = merge_reload_result(payload, reload_payload)
    result["http_status"] = status_code
    return result


@app.route("/api/blocklists/refresh", methods=["POST"])
def api_blocklists_refresh():
    """Re-download all blocklists, subtract whitelist, and reload unbound."""
    result = _do_blocklist_refresh()
    status_code = result.pop("http_status", 200)
    return jsonify(result), status_code


# --- Whitelist ---

@app.route("/api/whitelist")
def api_whitelist_list():
    """List all whitelisted domains."""
    return jsonify(load_whitelist())


@app.route("/api/whitelist", methods=["POST"])
def api_whitelist_add():
    """Add a domain to the whitelist."""
    data = request.get_json()
    if not data or "domain" not in data:
        return jsonify({"error": "Missing 'domain' field"}), 400

    domain = str(data["domain"]).strip().lower().rstrip(".")
    if not domain:
        return jsonify({"error": "Domain cannot be empty"}), 400
    if not is_valid_domain(domain):
        return jsonify({"error": "Invalid domain format"}), 400

    whitelist = load_whitelist()
    if domain in whitelist:
        return jsonify({"error": "Domain already whitelisted"}), 409

    whitelist.append(domain)
    save_whitelist(whitelist)
    return jsonify({"status": "added", "domain": domain}), 201


@app.route("/api/whitelist/<int:idx>", methods=["DELETE"])
def api_whitelist_remove(idx):
    """Remove a whitelisted domain by index."""
    whitelist = load_whitelist()
    if idx < 0 or idx >= len(whitelist):
        return jsonify({"error": "Invalid index"}), 404

    removed = whitelist.pop(idx)
    save_whitelist(whitelist)
    return jsonify({"status": "removed", "domain": removed})


# --- Local Records ---

@app.route("/api/local-records")
def api_local_records_list():
    """List all local DNS records."""
    normalized = []
    for rec in load_local_records():
        try:
            normalized.append(normalize_local_record(rec))
        except ValueError:
            normalized.append(rec)
    return jsonify(normalized)


@app.route("/api/local-records", methods=["POST"])
def api_local_records_add():
    """Add a local DNS record."""
    data = request.get_json() or {}
    try:
        record = normalize_local_record(data)
    except (ValueError, KeyError) as exc:
        _logger.warning("Rejected local record %r: %s", data, exc)
        return jsonify({"error": "Invalid local record data"}), 400

    records = load_local_records()

    for rec in records:
        try:
            existing = normalize_local_record(rec)
        except ValueError:
            continue
        if existing["hostname"] == record["hostname"] and existing["type"] == record["type"]:
            return jsonify({"error": "Hostname/type already exists"}), 409

    records.append(record)
    save_local_records(records)
    write_local_records_conf(records)

    reload_payload, status_code = apply_reload_pipeline("add_local_record", retries=1)
    payload = {"status": "added", "record": record}
    return jsonify(merge_reload_result(payload, reload_payload)), 201 if reload_payload["ok"] else status_code


@app.route("/api/local-records/<int:idx>", methods=["PATCH"])
def api_local_records_update(idx):
    """Switch the ACME DNS-01 exception of a local record on or off."""
    data = request.get_json() or {}
    enabled = data.get("allow_acme_challenge")
    records = load_local_records()
    if idx < 0 or idx >= len(records):
        return jsonify({"error": "Invalid index"}), 404
    try:
        if not isinstance(enabled, bool):
            raise ValueError("allow_acme_challenge must be true or false")
        records[idx] = normalize_local_record(dict(records[idx], allow_acme_challenge=enabled))
    except (ValueError, KeyError, AttributeError, TypeError):
        return jsonify({"error": "Invalid local record data"}), 400

    save_local_records(records)
    write_local_records_conf(records)
    reload_payload, status_code = apply_reload_pipeline("update_local_record", retries=1)
    return jsonify(merge_reload_result({"status": "updated"}, reload_payload)), status_code


@app.route("/api/local-records/<int:idx>", methods=["DELETE"])
def api_local_records_remove(idx):
    """Remove a local DNS record by index."""
    records = load_local_records()
    if idx < 0 or idx >= len(records):
        return jsonify({"error": "Invalid index"}), 404

    removed = records.pop(idx)
    save_local_records(records)
    write_local_records_conf(records)

    reload_payload, status_code = apply_reload_pipeline("delete_local_record", retries=1)
    payload = {"status": "removed", "record": removed}
    return jsonify(merge_reload_result(payload, reload_payload)), status_code


# --- Stub Zones ---

@app.route("/api/stub-zones")
def api_stub_zones_list():
    """List all stub zones."""
    return jsonify(load_stub_zones())


@app.route("/api/stub-zones", methods=["POST"])
@_serialized
def api_stub_zones_add():
    """Add a stub zone."""
    data = request.get_json()
    if not data or "name" not in data or "addr" not in data:
        return jsonify({"error": "Missing 'name' and/or 'addr' field"}), 400

    name, addr, error = config_gen.check_stub_zone(data["name"], data["addr"])
    if error:
        return jsonify({"error": error}), 400

    zones = load_stub_zones()

    for z in zones:
        if str(z.get("name", "")).strip().lower().rstrip(".") == name:
            return jsonify({"error": "Stub zone already exists"}), 409

    previous = list(zones)
    zones.append({"name": name, "addr": addr})
    save_stub_zones(zones)

    # Regenerate config and reload via centralized validation pipeline.
    config_gen.write_unbound_conf()
    reload_payload, status_code = apply_reload_pipeline("add_stub_zone", retries=1)
    if not reload_payload["check_ok"]:
        # Rejected by unbound-checkconf: drop the zone again, otherwise every later
        # settings change fails and the next start aborts on the saved entry.
        save_stub_zones(previous)
        config_gen.write_unbound_conf()
        return jsonify(merge_reload_result({"error": "Stub zone rejected by unbound-checkconf"}, reload_payload)), 400
    payload = {"status": "added", "name": name, "addr": addr}
    return jsonify(merge_reload_result(payload, reload_payload)), 201 if reload_payload["ok"] else status_code


@app.route("/api/stub-zones/<int:idx>", methods=["DELETE"])
@_serialized
def api_stub_zones_remove(idx):
    """Remove a stub zone by index."""
    zones = load_stub_zones()
    if idx < 0 or idx >= len(zones):
        return jsonify({"error": "Invalid index"}), 404

    removed = zones.pop(idx)
    save_stub_zones(zones)

    # Regenerate config and reload via centralized validation pipeline.
    config_gen.write_unbound_conf()
    reload_payload, status_code = apply_reload_pipeline("delete_stub_zone", retries=1)
    payload = {"status": "removed", "name": removed["name"]}
    return jsonify(merge_reload_result(payload, reload_payload)), status_code


# --- Cache ---

@app.route("/api/cache/flush", methods=["POST"])
def api_cache_flush():
    """Flush the entire DNS cache."""
    output, ok = run_unbound_control(["flush_zone", "."])
    if not ok:
        return jsonify({"error": "Failed to flush cache", "detail": output}), 500
    return jsonify({"status": "flushed"})


@app.route("/api/cache/flush-domain", methods=["POST"])
def api_cache_flush_domain():
    """Flush a specific domain from the DNS cache."""
    data = request.get_json()
    if not data or "domain" not in data:
        return jsonify({"error": "Missing 'domain' field"}), 400

    domain = data["domain"].strip()
    if not domain:
        return jsonify({"error": "Domain cannot be empty"}), 400
    if not is_valid_domain(domain):
        return jsonify({"error": "Invalid domain format"}), 400

    domain = domain.rstrip(".")
    output, ok = run_unbound_control(["flush", domain])
    if not ok:
        return jsonify({"error": "Failed to flush domain", "detail": output}), 500
    return jsonify({"status": "flushed", "domain": domain})


# --- Query Log ---

@app.route("/api/query-log")
def api_query_log():
    """Return the last ~100KB of query log parsed into entries."""
    if not os.path.exists(QUERY_LOG_FILE):
        return jsonify([])

    try:
        size = os.path.getsize(QUERY_LOG_FILE)
        read_bytes = min(size, 100 * 1024)
        with open(QUERY_LOG_FILE, "r") as f:
            if size > read_bytes:
                f.seek(size - read_bytes)
                f.readline()  # skip partial line
            text = f.read()
        return jsonify(parse_query_log(text))
    except Exception:
        _logger.exception("Failed to read query log")
        return jsonify({"error": "Failed to read query log"}), 500


@app.route("/api/query-log/clear", methods=["POST"])
def api_query_log_clear():
    """Truncate the query log file in place."""
    try:
        if os.path.exists(QUERY_LOG_FILE):
            with open(QUERY_LOG_FILE, "w"):
                pass
        old = QUERY_LOG_FILE + ".old"
        if os.path.exists(old):
            os.unlink(old)
        return jsonify({"ok": True, "message": "Query log cleared."})
    except OSError:
        _logger.exception("Failed to clear query log")
        return jsonify({"ok": False, "message": "Failed to clear query log"}), 500


@app.route("/api/top-domains")
def api_top_domains():
    """Return top 25 queried domains from the log."""
    if not os.path.exists(QUERY_LOG_FILE):
        return jsonify([])

    try:
        size = os.path.getsize(QUERY_LOG_FILE)
        read_bytes = min(size, 2 * 1024 * 1024)
        with open(QUERY_LOG_FILE, "r") as f:
            if size > read_bytes:
                f.seek(size - read_bytes)
                f.readline()  # skip partial line
            text = f.read()

        counts = {}
        for entry in parse_query_log(text):
            d = entry["domain"]
            counts[d] = counts.get(d, 0) + 1

        top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:25]
        return jsonify([{"domain": d, "count": c} for d, c in top])
    except Exception:
        _logger.exception("Failed to compute top domains")
        return jsonify({"error": "Failed to compute top domains"}), 500


# --- Config (Settings) ---

@app.route("/api/config")
def api_config_get():
    """Return current config and schema for the Settings UI."""
    config = config_gen.load_config()
    result = {"config": config, "schema": config_gen.CONFIG_SCHEMA}
    if os.path.exists(CUSTOM_CONFIG_WARNING_FILE):
        with open(CUSTOM_CONFIG_WARNING_FILE, "r") as f:
            result["custom_config_warning"] = f.read().strip()
    if os.path.exists(OVERLAY_WARNING_FILE):
        with open(OVERLAY_WARNING_FILE, "r") as f:
            result["overlay_warning"] = f.read().strip()
    result["overlay_status"] = {
        "overlay_present": os.path.exists(OVERLAY_FILE)
            and os.path.getsize(OVERLAY_FILE) > 0,
        "extra_present": os.path.exists(EXTRA_FILE)
            and os.path.getsize(EXTRA_FILE) > 0,
    }
    return jsonify(result)


@app.route("/api/config", methods=["PUT"])
@_serialized
def api_config_put():
    """Update config, regenerate unbound.conf, and reload."""
    data = request.get_json()
    if not data:
        return jsonify({"ok": False, "message": "No JSON body"}), 400

    # Merge submitted values onto current config
    current = config_gen.load_config()
    current.update(data)

    result = config_gen.apply_config(current, keep_cache=True)
    invalidate_control_cache()
    status_code = 200 if result["ok"] else 400
    return jsonify(result), status_code


@app.route("/api/config/validate-custom", methods=["POST"])
def api_config_validate_custom():
    """Validate the user's custom unbound.conf without restarting."""
    import tempfile

    if not os.path.exists(CUSTOM_CONFIG_PATH):
        return jsonify({
            "ok": False,
            "message": f"Custom config file not found at {CUSTOM_CONFIG_PATH}",
        })

    try:
        with tempfile.NamedTemporaryFile(suffix=".conf", dir="/tmp", delete=False) as tmp:
            tmp_path = tmp.name
            shutil.copy2(CUSTOM_CONFIG_PATH, tmp_path)

        result = subprocess.run(
            ["unbound-checkconf", tmp_path],
            capture_output=True, text=True, timeout=10,
        )
        os.unlink(tmp_path)

        if result.returncode == 0:
            return jsonify({"ok": True, "message": "Configuration is valid."})
        else:
            output = (result.stdout + result.stderr).strip()
            return jsonify({"ok": False, "message": output})
    except Exception:
        _logger.exception("Failed to validate custom config")
        return jsonify({"ok": False, "message": "Failed to validate custom config"})


# --- Upstream (DoT) status ---
# Unbound's infra cache keeps every server it talked to for about 15 minutes, with
# round-trip time and timeout counters. With forwarding, any other server in it means
# Unbound resolved recursively, which in hybrid mode is the unencrypted fallback.
#
# Unbound counts timeouts per query class (tA, tAAAA, tother, each capped at 3) and a
# successful answer only resets the counter of its own class. A server that answers A
# queries but never saw an AAAA answer (do-ip6: no, rarely used classes) keeps a non-zero
# counter for up to 15 minutes, although it works. So timeouts alone do not mean "down";
# the retransmission timeout (rto) does: Unbound doubles it after every timeout.

_INFRA_RE = re.compile(r"^(\S+)\s+\S+\s+ttl\s+\d+.*?\brtt\s+(\d+)\s+rto\s+(\d+)\s+tA\s+(\d+)\s+tAAAA\s+(\d+)\s+tother\s+(\d+)")
# Entries past their time to live are printed without counters: "<ip> <zone> expired rto <ms>".
_INFRA_EXPIRED_RE = re.compile(r"^(\S+)\s+\S+\s+expired\s+rto\s+(\d+)")
# Above this rto Unbound has backed off a server so far that it is treated as not answering.
# Measured with Unbound 1.26.3: a blackholed DoT server showed rto 12032 after three timeouts
# and 24064 after more; the rto of a reachable server is its round-trip time plus a margin
# (hundreds of milliseconds).
_RTO_DOWN_MS = 12000


def _infra_host(value):
    """Infra cache key: ip@port, with the default port 53 made explicit."""
    value = str(value).split("#", 1)[0]
    return value if "@" in value else value + "@53"


def parse_infra(text, forward_servers, own_hosts=()):
    """Return (per forward server status, number of other servers contacted).

    A forward server is "up" (no timeouts), "slow" (answers, but had timeouts) or "down"
    (rto above _RTO_DOWN_MS, or only an expired entry with such an rto); a server that is
    not in the cache at all has state None. Several lines for one server (it can be listed
    for more than one zone) are combined: the line with the lowest rto decides, so the order
    of the lines does not matter.
    own_hosts: addresses of servers the app configured itself (stub zones). Contacting them
    is normal operation, not a sign of recursive resolution.
    """
    wanted = {_infra_host(server): server for server in forward_servers}
    ignore = {_infra_host(h) for h in own_hosts}
    best, expired, others = {}, {}, set()
    for line in text.splitlines():
        line = line.strip()
        m = _INFRA_RE.match(line)
        if m:
            host = _infra_host(m.group(1))
            if host not in wanted:
                if host not in ignore:
                    others.add(host)
                continue
            rto = int(m.group(3))
            timeouts = sum(int(m.group(i)) for i in (4, 5, 6))
            entry = {"rtt_ms": int(m.group(2)), "rto_ms": rto, "timeouts": timeouts}
            old = best.get(host)
            if old is None or (rto, timeouts) < (old["rto_ms"], old["timeouts"]):
                best[host] = entry
            continue
        m = _INFRA_EXPIRED_RE.match(line)
        if m:
            host = _infra_host(m.group(1))
            if host in wanted:
                expired[host] = max(expired.get(host, 0), int(m.group(2)))
    servers = []
    for host, server in wanted.items():
        if host in best:
            entry = best[host]
            if entry["rto_ms"] >= _RTO_DOWN_MS:
                state = "down"
            else:
                state = "slow" if entry["timeouts"] else "up"
            servers.append(dict(entry, server=server, state=state, ok=state != "down"))
        elif expired.get(host, 0) >= _RTO_DOWN_MS:
            servers.append({"server": server, "state": "down", "ok": False, "rto_ms": expired[host]})
        else:
            servers.append({"server": server, "state": None, "ok": None})
    return servers, len(others)


def upstream_status():
    config = config_gen.load_config()
    forwards = config.get("forward_servers") or []
    if config.get("custom_config"):
        return {"mode": "custom"}
    if not forwards:
        return {"mode": "recursive"}
    mode = "hybrid" if config.get("forward_first") else "strict"
    raw, ok = run_unbound_control_cached(["dump_infra"])
    if not ok:
        return {"mode": mode, "error": "infra cache not readable"}
    stub_hosts = [addr for _name, addr in config_gen.load_stub_zones()]
    servers, others = parse_infra(raw, forwards, stub_hosts)
    return {
        "mode": mode,
        "tls": bool(config.get("forward_tls")),
        "servers": servers,
        "answering": sum(1 for s in servers if s["state"] in ("up", "slow")),
        # Only meaningful in hybrid mode; strict mode never resolves recursively.
        "fallback_recent": mode == "hybrid" and others > 0,
        "fallback_servers": others,
    }


@app.route("/api/upstream-status")
def api_upstream_status():
    return jsonify(upstream_status())


UPSTREAM_CHECK_INTERVAL = 60


def fallback_message(status):
    """Log text for the start of recursive fallback; says only what was measured."""
    if status.get("answering"):
        return ("Hybrid mode contacted servers outside the forward list: resolving "
                "recursively, unencrypted on port 53")
    return ("No forward server answering: hybrid mode is resolving recursively, "
            "unencrypted on port 53")


def _upstream_watch_loop():
    """Log when hybrid mode starts and stops using the unencrypted fallback."""
    was = False
    while True:
        time.sleep(UPSTREAM_CHECK_INTERVAL)
        try:
            status = upstream_status()
        except Exception:
            _logger.exception("Upstream status check failed")
            continue
        now = bool(status.get("fallback_recent"))
        if now and not was:
            _logger.warning(fallback_message(status))
        elif was and not now:
            _logger.info("Hybrid mode: no recursive fallback in the last 15 minutes")
        was = now


# --- Settings export / import ---
# Covers what the web UI manages. The user's own files in /config are not exported or
# written here; they are part of a Home Assistant backup.

def export_settings():
    return {
        "format": SETTINGS_EXPORT_FORMAT,
        "version": 1,
        "config": config_gen.load_config(),
        "blocklists": load_blocklists(),
        "whitelist": load_whitelist(),
        "local_records": load_local_records(),
        "stub_zones": load_stub_zones(),
    }


def check_settings_import(data):
    """Return (normalized settings, None) or (None, error). Writes nothing."""
    if (not isinstance(data, dict) or data.get("format") != SETTINGS_EXPORT_FORMAT
            or data.get("version") != 1):
        return None, "not an Unbound settings export"
    if not isinstance(data.get("config"), dict):
        return None, "config is missing"
    for key in ("blocklists", "whitelist", "local_records", "stub_zones"):
        if not isinstance(data.get(key), list):
            return None, f"{key} is missing"

    config = config_gen._defaults()
    config.update({k: v for k, v in data["config"].items() if k in config_gen.CONFIG_SCHEMA})
    errors = config_gen.validate_config(config)
    if errors:
        return None, "; ".join(errors)

    if not all(isinstance(u, str) and validate_blocklist_url(u)[0] for u in data["blocklists"]):
        return None, "invalid blocklist URL"
    if not all(is_valid_domain(d) for d in data["whitelist"]):
        return None, "invalid whitelist domain"
    records, skipped = split_local_records(data["local_records"])
    if skipped:
        return None, "invalid local record"
    zones = []
    for zone in data["stub_zones"]:
        if not isinstance(zone, dict):
            return None, "invalid stub zone"
        name, addr, error = config_gen.check_stub_zone(zone.get("name", ""), zone.get("addr", ""))
        if error:
            return None, f"invalid stub zone: {error}"
        zones.append({"name": name, "addr": addr})

    return {
        "config": config,
        "blocklists": data["blocklists"],
        "whitelist": [d.strip().lower().rstrip(".") for d in data["whitelist"]],
        "local_records": records,
        "stub_zones": zones,
    }, None


def _snapshot(paths):
    snapshot = {}
    for path in paths:
        try:
            with open(path, "rb") as f:
                snapshot[path] = f.read()
        except FileNotFoundError:
            snapshot[path] = None
    return snapshot


def _restore(snapshot):
    for path, content in snapshot.items():
        if content is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            with open(path, "wb") as f:
                f.write(content)


def import_settings(settings):
    """Write and apply checked settings; put the previous files back on failure."""
    snapshot = _snapshot([
        config_gen.CONFIG_FILE, BLOCKLISTS_FILE, BLOCKLIST_STATUS_FILE, WHITELIST_FILE,
        LOCAL_RECORDS_FILE, STUB_ZONES_FILE, BLOCKLIST_CONF, LOCAL_RECORDS_CONF, UNBOUND_CONF,
    ])
    try:
        save_blocklists(settings["blocklists"])
        save_whitelist(settings["whitelist"])
        save_local_records(settings["local_records"])
        save_stub_zones(settings["stub_zones"])
        write_local_records_conf(settings["local_records"])
        # The list limits depend on the imported setting, so store it before downloading.
        config_gen.save_config(settings["config"])
        _count, errors = write_blocklist_conf()
        # apply_config() compares with the stored values to detect "restart required".
        if snapshot[config_gen.CONFIG_FILE] is not None:
            _restore({config_gen.CONFIG_FILE: snapshot[config_gen.CONFIG_FILE]})
        result = config_gen.apply_config(settings["config"])
        if result["ok"] and (result.get("reload_ok") or result.get("restart_required")):
            if errors:
                result["message"] += f" {len(errors)} blocklist(s) could not be loaded."
            return result
    except Exception:
        _logger.exception("Settings import failed")
        result = {"message": "Settings import failed"}

    _restore(snapshot)
    apply_reload_pipeline("restore_after_import", retries=1)
    return {"ok": False, "message": "Import rejected, previous settings restored. " + result["message"]}


@app.route("/api/settings/export")
def api_settings_export():
    response = jsonify(export_settings())
    filename = time.strftime("unbound-settings-%Y-%m-%d_%H%M.json")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.route("/api/settings/import", methods=["POST"])
def api_settings_import():
    # get_json() only accepts application/json, which a cross-site form cannot send.
    settings, error = check_settings_import(request.get_json(silent=True))
    if error:
        return jsonify({"ok": False, "message": f"Import rejected: {error}"}), 400
    with _settings_lock:
        result = import_settings(settings)
    invalidate_control_cache()
    return jsonify(result), 200 if result["ok"] else 400


# --- Query log size cap ---

QUERY_LOG_CHECK_INTERVAL = 10 * 60  # seconds


def rotate_query_log(max_size=None):
    """Keep the query log under config_gen.LOG_MAX_SIZE while Unbound is running.

    The size was only checked when the config was generated, so a long-running app
    could fill /data. Copy to .old and truncate in place: Unbound keeps its file
    handle (append mode), owner and mode stay as run.sh created them.
    Returns True if the log was rotated.
    """
    limit = config_gen.LOG_MAX_SIZE if max_size is None else max_size
    try:
        if not os.path.exists(QUERY_LOG_FILE) or os.path.getsize(QUERY_LOG_FILE) <= limit:
            return False
        shutil.copyfile(QUERY_LOG_FILE, QUERY_LOG_FILE + ".old")
        with open(QUERY_LOG_FILE, "w"):
            pass
        return True
    except OSError:
        _logger.exception("Query log rotation failed")
        return False


def _query_log_rotation_loop():
    while True:
        time.sleep(QUERY_LOG_CHECK_INTERVAL)
        if rotate_query_log():
            _logger.info("Query log exceeded %d bytes, rotated to .old", config_gen.LOG_MAX_SIZE)


# --- Unbound messages while the query log is on ---
# With log-queries or log-replies Unbound writes everything, not only the query lines, to
# the query log file instead of the app log. This thread copies the other lines to the app
# log, with the Unix timestamp turned into a readable time. It sleeps in a blocking read on
# an inotify handle (no polling), reads only what was appended, and writes nothing to /data.

_LOG_TIMESTAMP_RE = re.compile(r"^\[(\d+)\]\s+")
# A query or reply line whatever the time format in front (Unix "[1766000000]", ISO or ASCII
# time from an own configuration): only the part from "unbound[pid:thread] info:" on counts.
_LOG_QUERY_BODY_RE = re.compile(
    r"unbound\[\d+:\d+\]\s+info:\s+"
    r"(\S+)\s+"
    r"(\S+\.)\s+"
    r"([A-Z][A-Z0-9]*)\s+"
    r"(?:IN|CH|HS|ANY|NONE)"
    r"(?:\s|$)"
)
FORWARD_COALESCE_SECONDS = 2.0
FORWARD_MAX_BYTES = 1024 * 1024


def forward_log_line(line):
    """App log text for one line of the query log file, or None for query/reply lines."""
    line = line.rstrip("\r\n")
    if not line.strip():
        return None
    m = _LOG_QUERY_BODY_RE.search(line)
    if m:
        try:
            ipaddress.ip_address(m.group(1))
            return None
        except ValueError:
            pass
    ts = _LOG_TIMESTAMP_RE.match(line)
    if not ts:
        return line
    try:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(int(ts.group(1))))
    except (ValueError, OverflowError, OSError):
        return line
    # %z gives +0100; ISO 8601 as printed by Unbound without a log file has +01:00.
    stamp = stamp[:-2] + ":" + stamp[-2:]
    return stamp + " " + line[ts.end():]


def read_new_log_lines(path, pos, limit=FORWARD_MAX_BYTES):
    """Return (complete lines appended since pos, new position), at most about limit bytes.

    Restarts after truncation. Callers read again until the position stops moving."""
    try:
        size = os.path.getsize(path)
        if size < pos:
            pos = 0
        if size == pos:
            return [], pos
        with open(path, "rb") as f:
            f.seek(pos)
            chunk = f.read(limit)
    except OSError:
        return [], pos
    end = chunk.rfind(b"\n")
    if end < 0:
        # No complete line yet; wait for more unless the chunk is already huge.
        return ([chunk.decode("utf-8", "replace")], pos + len(chunk)) if len(chunk) >= limit else ([], pos)
    lines = chunk[:end].decode("utf-8", "replace").split("\n")
    return lines, pos + end + 1


def forward_new_lines(path, pos, emit, chunk_bytes=FORWARD_MAX_BYTES):
    """Pass everything appended since pos to emit(text), in blocks of chunk_bytes, until the
    end of the file. Returns the new position."""
    while True:
        lines, new_pos = read_new_log_lines(path, pos, chunk_bytes)
        for raw in lines:
            text = forward_log_line(raw)
            if text:
                emit(text)
        if new_pos == pos:
            return pos
        pos = new_pos


def forward_start_position(path=None, env=None):
    """Where this run's part of the query log begins: the size run.sh read before it started
    Unbound (QUERY_LOG_START), so the start lines are passed on and earlier runs are not.
    Without that value (or if it is invalid or negative) the current end of the file. A value
    larger than the file means the file was rotated since: start from the beginning (0)."""
    path = path or QUERY_LOG_FILE
    env = os.environ if env is None else env
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    try:
        start = int(env.get("QUERY_LOG_START", ""))
    except ValueError:
        return size
    return start if 0 <= start <= size else (0 if start > size else size)


def _forward_unbound_messages():
    try:
        import ctypes
        import struct

        libc = ctypes.CDLL(None, use_errno=True)
        fd = libc.inotify_init1(os.O_CLOEXEC)
        if fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        folder, name = os.path.split(QUERY_LOG_FILE)
        in_modify, in_create, in_moved_to = 0x2, 0x100, 0x80
        if libc.inotify_add_watch(fd, folder.encode(), in_modify | in_create | in_moved_to) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch failed")
    except (ImportError, OSError, AttributeError):
        _logger.exception("Unbound messages cannot be copied to the app log while the query log is on")
        return
    pos = forward_start_position()
    # Lines Unbound wrote while this thread was starting are passed on right away.
    pos = forward_new_lines(QUERY_LOG_FILE, pos, lambda text: print(text, flush=True))
    wanted = name.encode()
    while True:
        try:
            data = os.read(fd, 8192)  # blocks until something in /data changed
        except OSError:
            _logger.exception("inotify read failed, Unbound messages are no longer copied")
            return
        touched, offset = False, 0
        while offset + 16 <= len(data):
            _wd, _mask, _cookie, length = struct.unpack_from("iIII", data, offset)
            event_name = data[offset + 16: offset + 16 + length].rstrip(b"\0")
            touched = touched or event_name == wanted
            offset += 16 + length
        if not touched:
            continue
        time.sleep(FORWARD_COALESCE_SECONDS)  # many queries arrive together: read once
        pos = forward_new_lines(QUERY_LOG_FILE, pos, lambda text: print(text, flush=True))


# --- Blocklist auto-refresh ---

BLOCKLIST_REFRESH_INTERVAL = 24 * 60 * 60  # 24 hours


def _blocklist_auto_refresh():
    """Background thread: refresh blocklists every 24 hours."""
    while True:
        time.sleep(BLOCKLIST_REFRESH_INTERVAL)
        try:
            blocklists = load_blocklists()
            if not blocklists:
                continue
            _logger.info("Auto-refreshing blocklists (%d URLs)...", len(blocklists))
            result = _do_blocklist_refresh()
            _logger.info(
                "Auto-refresh complete: %d domains blocked, %d errors",
                result["domains_blocked"], len(result["errors"]),
            )
        except Exception:
            _logger.exception("Auto-refresh failed")


if __name__ == "__main__":
    import sys

    if "--write-blocklist" in sys.argv:
        # Called by run.sh before Unbound starts: rebuild blocklist.conf from the saved URLs.
        # stdout carries only the domain count, problems go to stderr.
        logging.basicConfig(level=config_gen.python_log_level(helper=True))
        count, errors = write_blocklist_conf()
        for err in errors:
            print(f"Failed to download {err['url']}: {err['error']}", file=sys.stderr)
        print(count)
        sys.exit(0)

    if "--write-local-records" in sys.argv:
        # Called by run.sh before Unbound starts: rebuild local_records.conf from the saved
        # records. Invalid entries are skipped (and reported on stderr) instead of ending up
        # in a config that unbound-checkconf rejects, which would keep the app from starting.
        logging.basicConfig(level=config_gen.python_log_level(helper=True))
        raw_records = load_local_records()
        valid, skipped = split_local_records(raw_records)
        write_local_records_conf(valid)
        for rec in skipped:
            print(f"Skipping invalid local record {rec!r}", file=sys.stderr)
        print(len(valid))
        sys.exit(0)

    from waitress import serve

    logging.basicConfig(level=config_gen.python_log_level())
    _logger.info("Web UI starting (log level %s)", config_gen.app_log_level())
    _logger.debug("Debug logging is on (Unbound verbosity %d)", config_gen.effective_verbosity())

    t = threading.Thread(target=_blocklist_auto_refresh, daemon=True)
    t.start()
    threading.Thread(target=_query_log_rotation_loop, daemon=True).start()
    threading.Thread(target=_upstream_watch_loop, daemon=True).start()
    threading.Thread(target=_forward_unbound_messages, daemon=True).start()

    port = int(os.environ.get("INGRESS_PORT", 2137))
    serve(app, host="0.0.0.0", port=port, threads=WEB_THREADS,
          max_request_body_size=SETTINGS_IMPORT_MAX_BYTES)