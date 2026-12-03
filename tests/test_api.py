import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app import main
from app.db import Link, SessionLocal, utcnow

UA = {"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0 Safari/537"}


def stats(client, link, **kw):
    return client.get(f"/api/links/{link['code']}/stats", headers={"x-manage-token": link["manage_token"]}, **kw)


def test_create_and_redirect(client, make):
    link = make("https://example.com/hello")
    assert len(link["code"]) == 6 and link["short_url"].endswith("/" + link["code"])
    r = client.get("/" + link["code"], headers=UA)
    assert r.status_code == 302 and r.headers["location"] == "https://example.com/hello"


def test_custom_alias_and_duplicates(client, make):
    make(alias="my-promo")
    r = client.post("/api/links", json={"url": "https://example.org", "alias": "MY-PROMO"})
    assert r.status_code == 409
    assert client.post("/api/links", json={"url": "https://example.org", "alias": "api"}).status_code == 422


def test_rejects_bad_urls_via_api(client):
    for bad in ["http://localhost/x", "javascript:alert(1)", "http://169.254.169.254"]:
        assert client.post("/api/links", json={"url": bad}).status_code == 422


def test_clicks_are_recorded_and_bots_separated(client, make):
    link = make()
    for _ in range(3):
        client.get("/" + link["code"], headers={**UA, "referer": "https://news.ycombinator.com/item?id=1"})
    client.get("/" + link["code"], headers={"user-agent": "Googlebot/2.1"})
    s = stats(client, link).json()
    assert s["total_clicks"] == 3 and s["bot_clicks"] == 1 and s["unique_visitors"] == 1
    assert s["referrers"][0]["label"] == "news.ycombinator.com"
    assert s["browsers"][0]["label"] == "Chrome" and s["os"][0]["label"] == "Windows"
    assert len(s["series"]) == 30 and s["series"][-1]["clicks"] == 3


def test_stats_require_token(client, make):
    link = make()
    assert client.get(f"/api/links/{link['code']}/stats").status_code == 404
    bad = client.get(f"/api/links/{link['code']}/stats", headers={"x-manage-token": "nope"})
    assert bad.status_code == 404


def test_delete(client, make):
    link = make()
    assert client.delete(f"/api/links/{link['code']}", headers={"x-manage-token": "wrong"}).status_code == 404
    assert client.delete(f"/api/links/{link['code']}", headers={"x-manage-token": link["manage_token"]}).status_code == 200
    assert client.get("/" + link["code"]).status_code == 404


def test_expiry(client, make):
    link = make(expires_in_days=1)
    with SessionLocal() as db:
        row = db.query(Link).filter_by(code=link["code"]).one()
        row.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.get("/" + link["code"]).status_code == 410


def test_max_clicks_never_exceeded_under_concurrency(client, make):
    link = make(max_clicks=5)

    def hit(_):
        return client.get("/" + link["code"], headers=UA).status_code

    with ThreadPoolExecutor(12) as ex:
        codes = list(ex.map(hit, range(20)))
    assert codes.count(302) == 5 and codes.count(410) == 15


def test_create_rate_limit(client):
    codes = [client.post("/api/links", json={"url": f"https://example.com/{i}"}).status_code for i in range(12)]
    assert codes[:10] == [201] * 10 and codes[10] == 429
    assert client.post("/api/links", json={"url": "https://example.com/x"}).headers.get("retry-after")


def test_three_reports_disable_link(client, make):
    link = make()
    for i in range(3):
        main.limiter.reset()
        r = client.post("/api/report", json={"code": link["code"], "reason": "phishing"},
                        headers={"x-forwarded-for": f"9.9.9.{i}"})
        assert r.status_code == 200
    assert client.get("/" + link["code"]).status_code == 451


def test_same_reporter_counts_once(client, make):
    link = make()
    for _ in range(4):
        client.post("/api/report", json={"code": link["code"]}, headers={"x-forwarded-for": "8.8.8.8"})
    assert client.get("/" + link["code"], headers=UA).status_code == 302


def test_unknown_and_malformed_codes(client):
    assert client.get("/doesnotexist").status_code == 404
    assert client.get("/bad%20code!").status_code == 404


def test_health_and_index(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert client.get("/").status_code == 200
