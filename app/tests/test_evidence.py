from fastapi.testclient import TestClient

from plughub import evidence as ev


def test_store_query_csv(tmp_path):
    t = [1_800_000_000.0]
    e = ev.Evidence(tmp_path, clock=lambda: t[0])
    e.add("203.0.113.9", "probe", "/.env\x00bad")
    t[0] += 86400
    e.add("203.0.113.10", "login", None, "Pixel")
    e.trap({"t": round(t[0]) + 5, "ip": "198.51.100.7", "m": "POST", "path": "/remote/logincheck", "fp": "abcd1234", "to": "192.0.2.1",
            "cred": ["admin", "123456"], "urls": ["http://x/y"]}, "zgrab/0.x")
    assert [r["ip"] for r in e.query()] == ["198.51.100.7", "203.0.113.10", "203.0.113.9"]
    assert e.query("203.0.113.9")[0]["path"] == "/.env?bad"
    assert len(e.query("203.0.113.*")) == 2
    assert [r["ip"] for r in e.query(since=1_800_000_000 + 3600)] == ["198.51.100.7", "203.0.113.10"]
    r = e.query("198.51.100.7")[0]
    assert r["kind"] == "cred" and r["extra"]["cred"] == ["admin", "123456"] and r["ua"] == "zgrab/0.x" and r["host"] == "192.0.2.1"
    text = e.csv()
    assert text.splitlines()[0].startswith("time_utc,ip,kind") and "2027-01-15 08:00:00,203.0.113.9,probe" in text
    assert ev.Evidence(tmp_path).status()["n"] == 3  # 重新開也在


def test_api_evidence(app_module):
    m = app_module
    m.evidence.add("203.0.113.9", "probe", "/x", t=1_800_000_000)  # 台灣 2027-01-15 16:00
    async def local(scope, receive, send):
        await m.app({**scope, "client": ("127.0.0.1", 5555)}, receive, send)

    c = TestClient(local, base_url="https://10.0.2.77:8443")
    got = c.get("/api/evidence", params={"ip": "203.0.113.9", "from": "2027-01-15", "to": "2027-01-15"}).json()
    assert got["rows"] and got["rows"][0]["path"] == "/x"
    assert not c.get("/api/evidence", params={"ip": "203.0.113.9", "from": "2027-01-16"}).json()["rows"]
    assert c.get("/api/evidence", params={"from": "nope"}).status_code == 400
    r = c.get("/api/evidence.csv", params={"ip": "203.0.113.9"})
    assert r.headers["content-type"].startswith("text/csv") and "203.0.113.9" in r.text
    # 守門的紀錄會自動存進來
    m.guard.fail("203.0.113.44", "bait", path="/wp-login.php")
    assert [r["kind"] for r in m.evidence.query("203.0.113.44")] == ["ban", "bait"]  # 踩誘餌就封


def test_daily_counts(tmp_path):
    """每個 IP 每天（台灣時間）幾筆：家人登入不算；台灣時間跨日要分對。"""
    from plughub import evidence as ev

    e = ev.Evidence(tmp_path)
    base = 1796659200  # 2026-12-08 00:00 台灣時間
    e.add("1.1.1.1", "probe", "/a", t=base - 10)      # 12/7 23:59:50
    e.add("1.1.1.1", "probe", "/a", t=base + 10)      # 12/8
    e.add("1.1.1.1", "bait", "/b", t=base + 20)
    e.add("2.2.2.2", "login", t=base + 30)
    d = e.daily(base - 100)
    assert d == {"1.1.1.1": {"days": {"2026-12-07": 1, "2026-12-08": 2}, "last": base + 20}}
    assert e.daily(base) == {"1.1.1.1": {"days": {"2026-12-08": 2}, "last": base + 20}}
