"""Optional ntfy publisher.

The only outbound write of this app. It is off by default and sends nothing, not even a probe, while disabled.
One fixed server and topic from the app options; HTTPS only, no redirects, no user supplied URLs or headers.
Messages are built from counts and fixed text, never from names, addresses, notes or log lines.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import socket
import ssl
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from ..settings import quiet_third_party_logs
from ..storage import db
from .normalize import redact_text

log = logging.getLogger("storybook.notify")
quiet_third_party_logs()

TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_TITLE, MAX_MESSAGE = 100, 500
RETRY_BACKOFF = (60, 300, 900)
MAX_ATTEMPTS = 3
TTL_HOURS = 24
SEVERITY = {"info": 0, "warning": 1, "critical": 2}
KIND_SEVERITY = {"critical": "critical", "change": "warning", "info": "info", "test": "info"}
PRIORITY = {"info": "default", "warning": "high", "critical": "urgent"}
FORBIDDEN_HOSTS = {"localhost", "supervisor", "homeassistant", "hassio", "host.docker.internal"}
HA_INTERNAL = ipaddress.ip_network("172.30.32.0/23")   # Supervisor / Core network inside Home Assistant OS
RULE_DEFAULTS = {"events": {"critical": False, "change": False, "info": False}, "min_severity": "info",
                 "dedup_seconds": 3600, "daily_cap": 20, "quiet_hours": None}


@dataclass(frozen=True)
class NtfyConfig:
    enabled: bool = False
    url: str = ""
    topic: str = ""
    token: str = field(default="", repr=False)


CONFIG = NtfyConfig()


def configure(config: NtfyConfig) -> None:
    global CONFIG
    CONFIG = config


class InvalidTarget(Exception):
    pass


def blocked_address(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return (addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified or addr.is_reserved
            or (addr.version == 4 and addr in HA_INTERNAL))


def validate_target(url: str, topic: str) -> tuple[str, int, str, str]:
    """Returns (host, port, path_prefix, topic). Raises InvalidTarget with a short code."""
    if not url or not topic:
        raise InvalidTarget("not_configured")
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise InvalidTarget("https_required")
    if not parts.hostname or parts.username or parts.password:
        raise InvalidTarget("invalid_url")
    if parts.query or parts.fragment:
        raise InvalidTarget("invalid_url")
    host = parts.hostname.lower()
    if host in FORBIDDEN_HOSTS or host.endswith(".localhost"):
        raise InvalidTarget("blocked_host")
    try:
        literal = ipaddress.ip_address(host)
        if blocked_address(str(literal)):
            raise InvalidTarget("blocked_address")
    except ValueError:
        pass
    if not TOPIC_RE.match(topic):
        raise InvalidTarget("invalid_topic")
    try:
        port = parts.port or 443
    except ValueError:
        raise InvalidTarget("invalid_url")
    prefix = parts.path.rstrip("/")
    if prefix and not re.fullmatch(r"(/[A-Za-z0-9._~-]+)+", prefix):
        raise InvalidTarget("invalid_url")
    return host, port, prefix, topic


@dataclass
class SendResult:
    status: str                 # sent | retry | failed
    error: str = ""
    retry_after: int = 0


Resolver = Callable[[str, int], Awaitable[list[str]]]


async def default_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({i[4][0] for i in infos})


class Publisher:
    """Sends one message. The connection goes to a validated IP while TLS is verified against the real hostname,
    so a DNS answer that changes between check and connect (rebinding) cannot reach a blocked address."""

    def __init__(self, config: NtfyConfig, resolver: Resolver = default_resolver,
                 transport: httpx.AsyncBaseTransport | None = None, timeout: float = 10.0) -> None:
        self.config, self.resolver, self.transport, self.timeout = config, resolver, transport, timeout

    async def send(self, title: str, message: str, priority: str = "default", tags: str = "") -> SendResult:
        if not self.config.enabled:
            raise RuntimeError("publisher called while notifications are disabled")  # defence in depth: never sends
        try:
            host, port, prefix, topic = validate_target(self.config.url, self.config.topic)
        except InvalidTarget as bad:
            return SendResult("failed", str(bad))
        try:
            ips = await self.resolver(host, port)
        except OSError:
            return SendResult("retry", "dns_error")
        if not ips or any(blocked_address(ip) for ip in ips):
            return SendResult("failed", "blocked_address")
        ip = ips[0]
        literal = f"[{ip}]" if ":" in ip else ip
        headers = {"Host": host if port == 443 else f"{host}:{port}", "Title": title[:MAX_TITLE], "Priority": priority,
                   "Content-Type": "text/plain; charset=utf-8"}
        if tags:
            headers["Tags"] = tags
        if self.config.token:
            headers["Authorization"] = "Bearer " + self.config.token
        try:
            async with httpx.AsyncClient(verify=True, follow_redirects=False, timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(f"https://{literal}:{port}{prefix}/{topic}", content=message[:MAX_MESSAGE].encode("utf-8"),
                                             headers=headers, extensions={"sni_hostname": host})
        except httpx.TimeoutException:
            return SendResult("retry", "timeout")
        except httpx.TransportError as exc:
            if isinstance(exc.__cause__, ssl.SSLError) or "CERTIFICATE" in str(exc).upper() or "SSL" in str(exc).upper():
                return SendResult("failed", "tls_error")  # no downgrade, no retry
            return SendResult("retry", "network")
        code = response.status_code
        if 200 <= code < 300:
            return SendResult("sent")
        if 300 <= code < 400:
            return SendResult("failed", "redirect_refused")
        if code in (401, 403):
            return SendResult("failed", "auth")
        if code == 429:
            try:
                wait = int(response.headers.get("Retry-After", "300"))
            except ValueError:
                wait = 300
            return SendResult("retry", "rate_limited", max(30, min(wait, 3600)))
        if code >= 500:
            return SendResult("retry", f"http_{code}")
        return SendResult("failed", f"http_{code}")


# ---------------------------------------------------------------- rules and outbox

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_rules(db_path: Path) -> dict:
    conn = db.connect(db_path)
    try:
        row = conn.execute("SELECT value_redacted_json FROM settings WHERE key='notifications'").fetchone()
    finally:
        conn.close()
    stored = json.loads(row[0]) if row else {}
    rules = {**RULE_DEFAULTS, **{k: v for k, v in stored.items() if k in RULE_DEFAULTS}}
    rules["events"] = {**RULE_DEFAULTS["events"], **(stored.get("events") or {})}
    return rules


def save_rules(db_path: Path, rules: dict) -> dict:
    clean = {"events": {k: bool(rules.get("events", {}).get(k, False)) for k in RULE_DEFAULTS["events"]},
             "min_severity": rules.get("min_severity") if rules.get("min_severity") in SEVERITY else "info",
             "dedup_seconds": max(60, min(int(rules.get("dedup_seconds", 3600)), 7 * 86400)),
             "daily_cap": max(1, min(int(rules.get("daily_cap", 20)), 200)),
             "quiet_hours": None}
    quiet = rules.get("quiet_hours")
    if quiet:
        for part in ("start", "end"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(quiet.get(part, ""))):
                raise ValueError("quiet_hours must be HH:MM")
        clean["quiet_hours"] = {"start": quiet["start"], "end": quiet["end"]}
    conn = db.connect(db_path)
    try:
        conn.execute("INSERT INTO settings(key, value_redacted_json, updated_at) VALUES ('notifications', ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value_redacted_json=excluded.value_redacted_json, updated_at=excluded.updated_at",
                     (json.dumps(clean), _iso(_now())))
    finally:
        conn.close()
    return clean


def _in_quiet_hours(quiet: dict | None, local_now: datetime) -> datetime | None:
    """Returns the end of the quiet window if `local_now` is inside it."""
    if not quiet:
        return None
    start = dtime.fromisoformat(quiet["start"])
    end = dtime.fromisoformat(quiet["end"])
    now_t = local_now.time()
    inside = (start <= now_t < end) if start < end else (now_t >= start or now_t < end)
    if not inside:
        return None
    end_dt = local_now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    return end_dt if end_dt > local_now else end_dt + timedelta(days=1)


def enqueue(db_path: Path, kind: str, title: str, message: str, dedup_key: str, config: NtfyConfig | None = None,
            now: datetime | None = None, local_offset: timedelta = timedelta(0)) -> str:
    """Returns disabled | rule_off | filtered | duplicate | cap | queued. Writes nothing while disabled."""
    config = config or CONFIG
    if not config.enabled:
        return "disabled"
    now = now or _now()
    severity = KIND_SEVERITY[kind]
    rules = load_rules(db_path)
    if kind != "test":
        if not rules["events"].get(kind):
            return "rule_off"
        if SEVERITY[severity] < SEVERITY[rules["min_severity"]]:
            return "filtered"
    bucket = int(now.timestamp() // rules["dedup_seconds"])
    key = f"{kind}:{dedup_key}:{bucket}"
    payload = json.dumps({"title": redact_text(title)[:MAX_TITLE], "message": redact_text(message)[:MAX_MESSAGE],
                          "priority": PRIORITY[severity], "tags": severity})
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        today = _iso(now.replace(hour=0, minute=0, second=0, microsecond=0))
        sent_today = conn.execute("SELECT COUNT(*) FROM notifications_outbox WHERE status IN ('pending','sent') AND created_at >= ? AND kind != 'test'", (today,)).fetchone()[0]
        if kind != "test" and sent_today >= rules["daily_cap"]:
            conn.execute("ROLLBACK")
            return "cap"
        quiet_end = None if kind in ("critical", "test") else _in_quiet_hours(rules["quiet_hours"], now + local_offset)
        due = (quiet_end - local_offset) if quiet_end else now
        inserted = conn.execute(
            "INSERT OR IGNORE INTO notifications_outbox(event_key, kind, severity, status, next_attempt_at, expires_at, safe_payload_json, created_at) "
            "VALUES (?,?,?,'pending',?,?,?,?)",
            (key, kind, severity, _iso(due), _iso(now + timedelta(hours=TTL_HOURS)), payload, _iso(now))).rowcount
        conn.execute("COMMIT")
        return "queued" if inserted else "duplicate"
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


async def flush(db_path: Path, publisher: Publisher, now: datetime | None = None, limit: int = 10) -> dict:
    """Sends due messages. Disabled means: nothing is sent and waiting messages are suppressed."""
    now = now or _now()
    result = {"sent": 0, "retry": 0, "failed": 0, "expired": 0, "suppressed": 0}
    conn = db.connect(db_path)
    try:
        if not publisher.config.enabled:
            result["suppressed"] = conn.execute("UPDATE notifications_outbox SET status='suppressed', last_error='disabled' WHERE status='pending'").rowcount
            return result
        result["expired"] = conn.execute("UPDATE notifications_outbox SET status='expired', last_error='ttl' WHERE status='pending' AND expires_at < ?", (_iso(now),)).rowcount
        due = conn.execute("SELECT id, safe_payload_json, attempts FROM notifications_outbox WHERE status='pending' AND next_attempt_at <= ? "
                           "ORDER BY id LIMIT ?", (_iso(now), limit)).fetchall()
    finally:
        conn.close()
    for row_id, raw, attempts in due:
        payload = json.loads(raw)
        outcome = await publisher.send(payload["title"], payload["message"], payload["priority"], payload["tags"])
        attempts += 1
        conn = db.connect(db_path)
        try:
            if outcome.status == "sent":
                conn.execute("UPDATE notifications_outbox SET status='sent', attempts=?, sent_at=?, last_error=NULL WHERE id=?", (attempts, _iso(_now()), row_id))
                result["sent"] += 1
            elif outcome.status == "retry" and attempts < MAX_ATTEMPTS:
                wait = outcome.retry_after or RETRY_BACKOFF[min(attempts - 1, len(RETRY_BACKOFF) - 1)]
                conn.execute("UPDATE notifications_outbox SET attempts=?, next_attempt_at=?, last_error=? WHERE id=?",
                             (attempts, _iso(_now() + timedelta(seconds=wait)), outcome.error, row_id))
                result["retry"] += 1
            else:
                error = outcome.error if outcome.status == "failed" else "max_attempts:" + outcome.error
                conn.execute("UPDATE notifications_outbox SET status='failed', attempts=?, last_error=? WHERE id=?", (attempts, error[:60], row_id))
                result["failed"] += 1
        finally:
            conn.close()
    return result


def history(db_path: Path, limit: int = 50) -> list[dict]:
    conn = db.connect(db_path)
    try:
        rows = conn.execute("SELECT id, kind, severity, status, attempts, created_at, sent_at, last_error, safe_payload_json "
                            "FROM notifications_outbox ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    finally:
        conn.close()
    return [{"id": r[0], "kind": r[1], "severity": r[2], "status": r[3], "attempts": r[4], "created_at": r[5], "sent_at": r[6],
             "error": r[7], "title": json.loads(r[8])["title"]} for r in rows]


def public_config(config: NtfyConfig) -> dict:
    """What the UI may see: never the token, never the full URL (only scheme and host)."""
    shown = ""
    try:
        parts = urlsplit(config.url)
        shown = f"{parts.scheme}://{parts.hostname}" + (f":{parts.port}" if parts.port else "") if parts.hostname else ""
    except ValueError:
        shown = ""
    try:
        validate_target(config.url, config.topic)
        target_ok, target_error = True, None
    except InvalidTarget as bad:
        target_ok, target_error = False, str(bad)
    return {"enabled": config.enabled, "server": shown, "topic": config.topic, "token_set": bool(config.token),
            "target_valid": target_ok, "target_error": target_error if config.enabled or config.url else None}


# ---------------------------------------------------------------- events

def after_scan(db_path: Path, run_id: int) -> None:
    """Called after a scan. Counts only; nothing about the changed objects leaves the app."""
    conn = db.connect(db_path)
    try:
        changed = conn.execute("SELECT COUNT(*) FROM changes WHERE run_id=? AND review_state='proposed'", (run_id,)).fetchone()[0]
        recent = conn.execute("SELECT state FROM collection_runs ORDER BY id DESC LIMIT 3").fetchall()
    finally:
        conn.close()
    if changed:
        enqueue(db_path, "change", "Storybook: changes to review", f"{changed} inventory change(s) found in scan #{run_id}. Open Storybook to review them.", f"run{run_id}")
    if len(recent) == 3 and all(r[0] == "failed" for r in recent):
        enqueue(db_path, "critical", "Storybook: scans keep failing", "The last three scans failed. Open Storybook to see which source is affected.", f"fail{run_id}")
