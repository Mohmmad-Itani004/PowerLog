"""One test per acceptance criterion in SPEC.md (A1-A25).

Expected values are copied from SPEC.md, never from the code.
The clock is fixed so that "08:00 today" is 2026-12-10 08:00 Beirut time.
"""
import hashlib
import json
import re
from datetime import datetime
from html import unescape

import pytest
from fastapi.testclient import TestClient

from powerlog import main
from powerlog.main import BEIRUT, app

client = TestClient(app)
TODAY = (2026, 12, 10)
main.use_database("sqlite:///:memory:")  # tests never touch a real database


@pytest.fixture(autouse=True)
def empty_store():
    main.reset_store()
    client.cookies.clear()  # R11: no language cookie carried between tests
    yield
    main.reset_store()
    client.cookies.clear()


def at(hour, minute=0, day=TODAY[2]):
    """Set the clock to day/hour:minute (Beirut) and keep it there."""
    t = datetime(TODAY[0], TODAY[1], day, hour, minute, tzinfo=BEIRUT)
    main.set_clock(lambda: t)


def report(building, status, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post(f"/buildings/{building}/reports", json={"status": status}, headers=headers)


def many_ip(i):
    """A different client address for each i (so R9's per-client limit is not reached)."""
    return f"10.{i // 65536 % 256}.{i // 256 % 256}.{i % 256}"


def test_A1_post_returns_201_id_1_and_status_is_edl():
    at(8)
    r = report("b1", "EDL")
    assert r.status_code == 201
    assert r.json()["id"] == 1
    assert r.json()["reported_at"] == "2026-12-10T08:00:00+02:00"
    s = client.get("/buildings/b1/status")
    assert s.status_code == 200
    assert s.json()["status"] == "EDL"
    assert report("b1", "NONE").json()["id"] == 2
    assert report("b2", "EDL").json()["id"] == 3


def test_A2_status_solar_returns_422():
    assert report("b1", "SOLAR").status_code == 422
    assert report("b1", "edl").status_code == 422


def test_A3_building_id_of_80_characters_ok_81_returns_422():
    assert report("b" * 80, "EDL").status_code == 201
    assert report("b" * 81, "EDL").status_code == 422
    for bad in ("b_1", "b.1", "b 1"):
        assert report(bad, "EDL").status_code == 422, bad
    assert client.post("/buildings//reports", json={"status": "EDL"}).status_code == 422


def test_A4_unknown_building_status_returns_404():
    assert client.get("/buildings/nope/status").status_code == 404


def test_A5_status_none_since_10():
    at(8)
    report("b1", "EDL")
    at(10)
    report("b1", "NONE")
    s = client.get("/buildings/b1/status").json()
    assert s["status"] == "NONE"
    assert s["since"] == "2026-12-10T10:00:00+02:00"


def test_A6_repeated_status_is_not_a_change():
    at(8)
    report("b1", "EDL")
    at(9)
    report("b1", "EDL")
    at(10)
    report("b1", "NONE")
    timeline = client.get("/buildings/b1/timeline").json()
    assert [(e["status"], e["at"]) for e in timeline] == [
        ("EDL", "2026-12-10T08:00:00+02:00"),
        ("NONE", "2026-12-10T10:00:00+02:00"),
    ]
    assert client.get("/buildings/b1/status").json()["since"] == "2026-12-10T10:00:00+02:00"


def test_A7_timeline_shows_only_today():
    at(23, 30, day=9)
    report("b1", "NONE")
    at(7)
    report("b1", "EDL")
    timeline = client.get("/buildings/b1/timeline").json()
    assert [(e["status"], e["at"]) for e in timeline] == [("EDL", "2026-12-10T07:00:00+02:00")]


def test_A8_buildings_are_separate():
    at(8)
    report("b1", "EDL")
    report("b2", "NONE")
    assert client.get("/buildings/b1/status").json()["status"] == "EDL"
    assert client.get("/buildings/b2/status").json()["status"] == "NONE"


def test_A9_page_shows_status_time_and_three_buttons():
    at(8)
    report("b1", "EDL")
    page = client.get("/buildings/b1")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    html = page.text
    assert "10/12/2026" in html
    assert '<div class="status EDL">EDL</div>' in html  # the large status text, not a button
    assert "08:00" in html
    history = re.sub(r"<[^>]+>", "", html.split("Today's history")[1])
    assert "08:00 EDL" in history
    assert html.count("<button") == 3
    for label in ("EDL", "Generator", "No power"):
        assert f">{label}</button>" in html


def test_A10_yesterdays_reports_are_deleted_at_midnight():
    at(23, 30, day=9)
    report("b1", "EDL")
    at(8)
    assert client.get("/buildings/b1/status").status_code == 404
    assert client.get("/buildings/b1/timeline").json() == []


def test_A11_reports_survive_a_restart(tmp_path):
    db = f"sqlite:///{tmp_path / 'powerlog.db'}"
    main.use_database(db)
    try:
        at(8)
        report("b1", "EDL")
        main.use_database(db)  # restart: new connection to the same database
        at(9)
        s = client.get("/buildings/b1/status").json()
        assert s["status"] == "EDL"
        assert s["since"] == "2026-12-10T08:00:00+02:00"
    finally:
        main.use_database("sqlite:///:memory:")


def test_A12_missing_status_returns_422_and_stores_nothing():
    r = client.post("/buildings/b1/reports", json={})
    assert r.status_code == 422
    assert client.get("/buildings/b1/status").status_code == 404


def test_A13_page_shows_last_report_age_and_stale_warning():
    at(8)
    report("b1", "EDL")
    at(9)
    report("b1", "EDL")
    at(10, 59)
    assert "This may be out of date" not in client.get("/buildings/b1").text
    at(11)
    assert "This may be out of date" in client.get("/buildings/b1").text
    at(11, 5)
    html = client.get("/buildings/b1").text
    assert "since 08:00" in html
    assert "Last report 2 h 5 min ago (09:00)" in html
    assert "This may be out of date" in html


def test_A14_usage_counts_survive_midnight_and_hide_names():
    at(8, day=9)
    report("b1", "EDL")
    report("b1", "NONE")
    report("b2", "EDL")
    at(8)
    report("b1", "GENERATOR")
    s = client.get("/stats.json").json()
    assert s["total_reports"] == 4
    assert s["total_buildings"] == 2
    assert s["active_days"] == 2
    assert s["per_day"] == [
        {"day": "2026-12-09", "buildings": 2, "reports": 3},
        {"day": "2026-12-10", "buildings": 1, "reports": 1},
    ]
    page = client.get("/stats").text
    assert "<td>09/12/2026</td><td>2</td><td>3</td>" in page
    assert "b1" not in page and "b2" not in page


def test_A15_city_street_and_building_name():
    home = client.get("/").text
    for field in ('id="city"', 'id="street"', 'id="building"'):
        assert field in home
    at(8)
    code = "beirut--hamra-street--ghalayini-building"
    assert report(code, "EDL").status_code == 201
    page = client.get(f"/buildings/{code}").text
    assert "<h1>Ghalayini Building</h1>" in page
    assert "Hamra Street &middot; Beirut" in page


def test_A16_ten_reports_per_minute_per_client():
    at(8)
    for _ in range(10):
        assert report("b1", "EDL", ip="1.2.3.4, 10.0.0.1").status_code == 201
    r = report("b1", "EDL", ip="1.2.3.4, 10.0.0.1")
    assert r.status_code == 429
    assert "Too many reports" in r.json()["detail"]
    assert client.get("/stats.json").json()["total_reports"] == 10
    assert report("b1", "EDL", ip="5.6.7.8").status_code == 201
    at(8, 1)
    assert report("b1", "EDL", ip="1.2.3.4").status_code == 201
    at(9)  # no X-Forwarded-For: the connection address counts
    for _ in range(10):
        assert report("b1", "EDL").status_code == 201
    assert report("b1", "EDL").status_code == 429


def test_A17_five_hundred_reports_per_building_per_day():
    at(8)
    for i in range(500):
        assert report("b1", "EDL", ip=many_ip(i)).status_code == 201
    r = report("b1", "EDL", ip="9.9.9.9")
    assert r.status_code == 429
    assert "500 reports today" in r.json()["detail"]
    assert report("b2", "EDL", ip="9.9.9.9").status_code == 201
    at(8, day=11)
    assert report("b1", "EDL", ip="9.9.9.9").status_code == 201


def test_A18_one_building_never_removes_another_buildings_reports():
    at(7)
    report("b2", "EDL")
    at(8)
    for i in range(500):
        report("b1", "NONE", ip=many_ip(i))
    s = client.get("/buildings/b2/status").json()
    assert s["status"] == "EDL"
    assert s["since"] == "2026-12-10T07:00:00+02:00"
    timeline = client.get("/buildings/b2/timeline").json()
    assert [(e["status"], e["at"]) for e in timeline] == [("EDL", "2026-12-10T07:00:00+02:00")]


def test_A19_usage_stores_a_hash_not_the_building_code():
    at(8)
    report("b1", "EDL")
    with main._lock, main._db() as db:
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'usage%'").fetchall()]
        rows = [row for t in tables for row in db.execute(f"SELECT * FROM {t}").fetchall()]
    values = [str(v) for row in rows for v in row]
    assert hashlib.sha256(b"b1").hexdigest() in values
    assert not any("b1" == v for v in values)


def test_A20_at_most_200_buildings_counted_per_day():
    at(8)
    for i in range(201):
        assert report(f"b{i}", "GENERATOR", ip=many_ip(i)).status_code == 201
    assert client.get("/stats.json").json()["total_buildings"] == 200
    assert client.get("/buildings/b200/status").json()["status"] == "GENERATOR"


def test_A21_share_on_whatsapp_link():
    html = client.get("http://testserver/buildings/b1").text
    link = ("https://wa.me/?text=Is%20the%20power%20on%20in%20our%20building%3F%20Live%20status"
            "%20on%20PowerLog%3A%20http%3A%2F%2Ftestserver%2Fbuildings%2Fb1")
    tag = re.search(r'<a [^>]*href="https://wa\.me/[^>]*>Share on WhatsApp</a>', html)
    assert tag, "no Share on WhatsApp link"
    assert f'href="{link}"' in tag.group(0)
    assert 'target="_blank"' in tag.group(0)
    copy = re.search(r'<a [^>]*>Copy link</a>', html)
    assert copy, "no Copy link button"
    assert 'href="http://testserver/buildings/b1"' in copy.group(0)
    assert 'Link copied ✓' in copy.group(0)
    share = re.search(r'<a [^>]*>Share…</a>', html)
    assert share, "no Share… button"
    assert re.search(r"\shidden[\s>=]", share.group(0)), "Share… must be hidden by default"
    assert html.count("<button") == 3
    html = client.get("/buildings/b1", headers={"X-Forwarded-Proto": "https"}).text
    assert "https%3A%2F%2Ftestserver%2Fbuildings%2Fb1" in html
    copy = re.search(r'<a [^>]*>Copy link</a>', html)
    assert copy and 'href="https://testserver/buildings/b1"' in copy.group(0)
    html = client.get("/buildings/b1?lang=ar").text
    for text in ("نسخ الرابط", "تم نسخ الرابط ✓", "مشاركة…"):
        assert text in html


def visible_text(html):
    """The text a person sees: the body without scripts and tags."""
    body = html.split("<body>", 1)[1]
    body = re.sub(r"<script.*?</script>", " ", body, flags=re.S)
    return unescape(re.sub(r"<[^>]+>", " ", body))


def test_A22_building_page_in_arabic_and_remembered():
    at(8)
    report("b1", "EDL")
    r = client.get("/buildings/b1?lang=ar")
    assert r.status_code == 200
    html = r.text
    assert '<html lang="ar" dir="rtl">' in html
    assert '<div class="status EDL">كهرباء الدولة</div>' in html
    assert html.count("<button") == 3
    for label in ("كهرباء الدولة", "موتير", "ما في كهرباء"):
        assert f">{label}</button>" in html
    assert "شو وضع الكهرباء هلّق؟" in html
    assert r.cookies.get("lang") == "ar"
    again = client.get("/buildings/b1").text  # no ?lang: the cookie decides
    assert '<html lang="ar" dir="rtl">' in again
    assert '<div class="status EDL">كهرباء الدولة</div>' in again
    r = client.get("/buildings/b1?lang=en")
    assert '<html lang="en"' in r.text
    assert '<div class="status EDL">EDL</div>' in r.text
    assert r.cookies.get("lang") == "en"


def test_A23_every_page_has_the_switch_and_arabic_text():
    at(8)
    report("b1", "EDL")
    pages = ["/", "/buildings/b1", "/stats", "/buildings/b_1"]
    for path in pages:
        html = client.get(path + "?lang=ar").text
        assert 'dir="rtl"' in html, path
        assert re.search(r"<a [^>]*>English</a>", html), path
        text = visible_text(html)
        for allowed in ("PowerLog", "EDL", "English", "b1"):
            text = text.replace(allowed, "")
        assert not re.search(r"[A-Za-z]", text), (path, re.findall(r"[A-Za-z]+", text))
    assert "ارجع واكتب المدينة والشارع واسم المبنى" in client.get("/buildings/b_1?lang=ar").text
    for path in pages:
        html = client.get(path + "?lang=en").text
        assert re.search(r"<a [^>]*>عربي</a>", html), path
        assert 'class="lang-btn"' in html, path  # clear button, from user feedback
    assert "Go back and type your city, street and building name" in client.get("/buildings/b_1?lang=en").text


def test_A24_arabic_age_warning_and_limit_message():
    client.get("/?lang=ar")  # sets the cookie lang=ar
    at(8)
    report("b1", "EDL")
    at(9)
    report("b1", "EDL")
    at(11, 5)
    html = client.get("/buildings/b1").text
    assert "آخر تحديث: قبل 2 س 5 د (09:00)" in html
    assert "قد تكون هذه المعلومات قديمة" in html
    for _ in range(10):
        assert report("b1", "EDL", ip="1.2.3.4").status_code == 201
    r = report("b1", "EDL", ip="1.2.3.4")
    assert r.status_code == 429
    assert r.json()["detail"] == "بلاغات كثيرة من اتصالك (10 في الدقيقة كحد أقصى). انتظر دقيقة وحاول مجدداً."


def test_A25_todays_hours_per_status():
    at(7)
    assert not re.search(r"\d+h \d\dm", visible_text(client.get("/buildings/b1").text))
    at(8)
    report("b1", "EDL")
    at(8, 45)
    summary = re.findall(r"\b(?:EDL|Generator|No power) \d+h \d\dm",
                         visible_text(client.get("/buildings/b1").text))
    assert summary == ["EDL 0h 45m"]  # no other status shown
    at(10)
    report("b1", "EDL")
    at(14, 20)
    report("b1", "GENERATOR")
    at(17, 30)
    report("b1", "NONE")
    at(18, 35)
    assert "EDL 6h 20m · Generator 3h 10m · No power 1h 05m" in visible_text(client.get("/buildings/b1").text)
    assert ("كهرباء الدولة 6س 20د · موتير 3س 10د · ما في كهرباء 1س 5د"
            in visible_text(client.get("/buildings/b1?lang=ar").text))


def test_A26_alert_when_the_status_changed():
    at(8)
    report("b1", "GENERATOR")
    html = client.get("/buildings/b1").text
    assert 'data-status="GENERATOR"' in html
    assert '<div id="changed" class="changed" role="alert" hidden></div>' in html
    assert json.dumps("⚡ Power changed: {from} → {to}") in html
    assert '"GENERATOR": "Generator"' in html
    html = client.get("/buildings/b1?lang=ar").text
    assert json.dumps("⚡ تغيّرت الكهرباء: {from} ← {to}") in html
    assert '"GENERATOR": "موتير"' in html
    client.cookies.clear()
    assert 'id="now" data-status=""' in client.get("/buildings/b9").text
