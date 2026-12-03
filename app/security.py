"""Abuse protection: URL validation, reserved aliases, rate limiting."""
import ipaddress
import os
import re
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

MAX_URL_LEN = 2048
ALIAS_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
RESERVED = {"api", "static", "admin", "health", "docs", "openapi", "redoc", "stats",
            "login", "favicon", "robots", "assets", "s", "report", "about"}
BUILTIN_BLOCKED_DOMAINS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "is.gd", "ow.ly",
                           "example-malware.test", "phishing.test"}


class UrlRejected(ValueError):
    pass


def blocked_domains() -> set[str]:
    extra = {d.strip().lower() for d in os.environ.get("BLOCKED_DOMAINS", "").split(",") if d.strip()}
    return BUILTIN_BLOCKED_DOMAINS | extra


def validate_url(raw: str, own_host: str | None = None) -> str:
    """Return a normalised URL or raise UrlRejected with a user-safe reason."""
    raw = (raw or "").strip()
    if not raw:
        raise UrlRejected("Enter a URL.")
    if len(raw) > MAX_URL_LEN:
        raise UrlRejected("That URL is too long (max 2048 characters).")
    if any(ord(c) < 32 or c in " \\" for c in raw):
        raise UrlRejected("The URL contains invalid characters.")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise UrlRejected("Only http and https links are allowed.")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UrlRejected("The URL has no host name.")
    if parts.username or parts.password:
        raise UrlRejected("URLs with embedded credentials are not allowed.")
    try:
        parts.port
    except ValueError:
        raise UrlRejected("The URL has an invalid port.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            raise UrlRejected("Links to private or local addresses are not allowed.")
    else:
        if host == "localhost" or host.endswith((".local", ".internal", ".localhost", ".lan")):
            raise UrlRejected("Links to private or local addresses are not allowed.")
        if "." not in host:
            raise UrlRejected("The URL needs a real domain name.")
    if own_host and host == own_host.lower().split(":")[0]:
        raise UrlRejected("You can't shorten a link that points back to this service.")
    bad = blocked_domains()
    if any(host == d or host.endswith("." + d) for d in bad):
        raise UrlRejected("This domain is not allowed (blocked or another link shortener).")
    return parts.geturl()


def validate_alias(alias: str) -> str:
    if not ALIAS_RE.match(alias):
        raise UrlRejected("Custom alias must be 3-32 letters, numbers, dashes or underscores.")
    if alias.lower() in RESERVED:
        raise UrlRejected("That alias is reserved.")
    return alias


class RateLimiter:
    """Sliding-window limiter, in memory (per process). Fine for a single small service;
    use Redis if you scale to many instances."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()
        self.last_sweep = time.monotonic()

    def check(self, key: str, limit: int, window: float) -> tuple[bool, int]:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(q[0] + window - now) + 1)
            q.append(now)
            if now - self.last_sweep > 120:
                self.last_sweep = now
                for k in [k for k, v in self.hits.items() if not v or v[-1] <= now - 3600]:
                    del self.hits[k]
            return True, 0

    def reset(self):
        with self.lock:
            self.hits.clear()
