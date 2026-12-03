from app.analytics import parse_ua, referrer_host, visitor_id

CHROME_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605 Version/17.0 Mobile Safari/604"


def test_parse_desktop_and_mobile():
    a = parse_ua(CHROME_WIN)
    assert (a["browser"], a["os"], a["device"], a["is_bot"]) == ("Chrome", "Windows", "Desktop", False)
    b = parse_ua(IPHONE)
    assert (b["browser"], b["os"], b["device"]) == ("Safari", "iOS", "Mobile")


def test_bots_detected():
    assert parse_ua("Googlebot/2.1")["is_bot"]
    assert parse_ua("curl/8.0")["is_bot"]
    assert parse_ua("")["is_bot"]


def test_referrer_host():
    assert referrer_host(None) == "Direct"
    assert referrer_host("https://www.google.com/search?q=x") == "google.com"


def test_visitor_id_stable_per_day_and_anonymous():
    assert visitor_id("1.2.3.4", "ua") == visitor_id("1.2.3.4", "ua")
    assert visitor_id("1.2.3.4", "ua") != visitor_id("1.2.3.5", "ua")
    assert "1.2.3.4" not in visitor_id("1.2.3.4", "ua")
