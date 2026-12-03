"""User-agent parsing, anonymous visitor hashing and stats aggregation."""
import hashlib
import os
import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Click

SALT = os.environ.get("VISITOR_SALT", "trimly-dev-salt")
BOT_RE = re.compile(r"bot|crawl|spider|slurp|facebookexternalhit|preview|curl|wget|python-requests|httpx|headless",
                    re.I)


def parse_ua(ua: str) -> dict:
    ua = ua or ""
    if re.search(r"Edg/", ua):
        browser = "Edge"
    elif re.search(r"OPR/|Opera", ua):
        browser = "Opera"
    elif re.search(r"Firefox/", ua):
        browser = "Firefox"
    elif re.search(r"Chrome/|CriOS/", ua):
        browser = "Chrome"
    elif re.search(r"Safari/", ua):
        browser = "Safari"
    else:
        browser = "Other"
    if re.search(r"Windows", ua):
        os_ = "Windows"
    elif re.search(r"Android", ua):
        os_ = "Android"
    elif re.search(r"iPhone|iPad|iPod|iOS", ua):
        os_ = "iOS"
    elif re.search(r"Mac OS X|Macintosh", ua):
        os_ = "macOS"
    elif re.search(r"Linux|X11", ua):
        os_ = "Linux"
    else:
        os_ = "Other"
    if re.search(r"iPad|Tablet", ua):
        device = "Tablet"
    elif re.search(r"Mobile|iPhone|Android", ua):
        device = "Mobile"
    else:
        device = "Desktop"
    return {"browser": browser, "os": os_, "device": device, "is_bot": bool(BOT_RE.search(ua)) or not ua}


def referrer_host(ref: str | None) -> str:
    if not ref:
        return "Direct"
    host = (urlsplit(ref).hostname or "").lower()
    return host[4:] if host.startswith("www.") else (host or "Direct")


def hash_ip(ip: str) -> str:
    return hashlib.sha256(f"{SALT}:{ip}".encode()).hexdigest()


def visitor_id(ip: str, ua: str, now: datetime | None = None) -> str:
    """Anonymous, rotates daily: counts unique visitors without storing IPs."""
    day = (now or datetime.utcnow()).strftime("%Y-%m-%d")
    return hashlib.sha256(f"{SALT}:{day}:{ip}:{ua}".encode()).hexdigest()[:16]


def _top(counter: Counter, n=6):
    total = sum(counter.values()) or 1
    return [{"label": k, "count": v, "pct": round(100 * v / total)} for k, v in counter.most_common(n)]


def compute_stats(db: Session, link, days: int = 30) -> dict:
    now = datetime.utcnow()
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    base = (Click.link_id == link.id, Click.is_bot.is_(False))
    total_humans = db.scalar(select(func.count()).where(*base)) or 0
    total_bots = db.scalar(select(func.count()).where(Click.link_id == link.id, Click.is_bot.is_(True))) or 0
    unique = db.scalar(select(func.count(func.distinct(Click.visitor))).where(*base)) or 0
    rows = db.execute(select(Click.ts, Click.referrer, Click.browser, Click.os, Click.device)
                      .where(*base, Click.ts >= since)).all()
    per_day = Counter()
    refs, browsers, oses, devices = Counter(), Counter(), Counter(), Counter()
    per_hour = Counter()
    for ts, ref, br, os_, dev in rows:
        per_day[ts.strftime("%Y-%m-%d")] += 1
        refs[ref or "Direct"] += 1
        browsers[br or "Other"] += 1
        oses[os_ or "Other"] += 1
        devices[dev or "Desktop"] += 1
        if ts >= now - timedelta(hours=24):
            per_hour[ts.strftime("%H")] += 1
    series = []
    for i in range(days):
        d = (since + timedelta(days=i)).strftime("%Y-%m-%d")
        series.append({"date": d, "clicks": per_day.get(d, 0)})
    return {
        "code": link.code, "url": link.url, "created_at": link.created_at.isoformat() + "Z",
        "expires_at": link.expires_at.isoformat() + "Z" if link.expires_at else None,
        "max_clicks": link.max_clicks, "disabled": link.disabled, "disabled_reason": link.disabled_reason,
        "total_clicks": total_humans, "unique_visitors": unique, "bot_clicks": total_bots,
        "last_24h": sum(per_hour.values()),
        "series": series, "referrers": _top(refs), "browsers": _top(browsers),
        "os": _top(oses), "devices": _top(devices),
    }
