from fastapi.testclient import TestClient

from plughub import recon as rc
from plughub.secwatch import host_diff

OUT = ("203.0.113.9", 5555)
HOME = ("10.0.2.50", 5555)
RP = "home.example.org"


def test_recon_signals(tmp_path):
    t = [1_800_000_000.0]
    r = rc.Recon(tmp_path, clock=lambda: t[0])
    # 同一個單位、換 IP、好幾週回來、網址越試越多
    for week in range(5):
        for i in range(4):
            r.see(f"198.51.100.{week}", "probe", f"/x{week}-{i}")
        t[0] += 7 * 86400
    r.see("192.0.2.1", "trap", "/.env")  # 只敲 IP 的：不算知道網址
    r.see("192.0.2.2", "unknown", "/api/plugs")  # 知道網址
    r.flag("192.0.2.3", "app")
    r.see("192.0.2.4", "probe", rc.TRIP_PATHS[0])
    r.see("192.0.2.9", "login", "/", device="Pixel")  # 家人：不記
    r.see("192.0.2.5", "probe", "/a")
    org = lambda ip: {"org": "Evil Hosting"} if ip.startswith("198.51.100.") else None  # noqa: E731
    sig = r.analyze(org, lambda ip: ip == "192.0.2.5", set())
    by = {s["key"]: s for s in sig}
    assert by["Evil Hosting"]["kind"] == "cloud"
    assert "192.0.2.9" not in r.src
    assert set(by["Evil Hosting"]["signals"]) >= {"return", "grow"} and by["Evil Hosting"]["nips"] == 5
    assert by["192.0.2.4"]["signals"][0] == "trip" and sig[0]["key"] == "192.0.2.4"
    assert "app" in by["192.0.2.3"]["signals"]
    assert "name" in by["192.0.2.2"]["signals"]
    assert "192.0.2.1" not in by and "192.0.2.5" not in by  # 研究掃描不算
    assert "192.0.2.2" not in {s["key"] for s in r.analyze(org, lambda ip: False, {"192.0.2.2"})}
    r.save(force=True)
    assert len(rc.Recon(tmp_path).src) == len(r.src)


def test_relay_rotation_and_kinds(tmp_path):
    t = [1_800_000_000.0]
    r = rc.Recon(tmp_path, clock=lambda: t[0])
    r.tor = {"203.0.113.50"}
    info = {"198.51.100.1": {"org": "China Mobile"}, "198.51.100.2": {"org": "China Mobile"}, "192.0.2.7": {"org": "Zenlayer Inc"},
            "192.0.2.8": {"org": "Speakeasy DSL"}, "192.0.2.20": {"org": "M247 Europe"}, "192.0.2.21": {"org": "Shadowserver"}}
    for i, ip in enumerate(["198.51.100.1", "198.51.100.2", "192.0.2.7", "198.51.100.1", "192.0.2.8"]):
        t[0] += 5
        r.see(ip, "trap", "/")
        r.hit(ip, "aaaa1111")
    r.hit("198.51.100.1", "aaaa1111")  # 1 分鐘內同一支工具同一個 IP：只記一次
    assert len(r.hits) == 4
    # 另一支工具：慢慢換（每次隔 10 分鐘）不算輪換；家人用的手機換網路也不會到 3 個
    for ip in ["192.0.2.30", "192.0.2.31", "192.0.2.32"]:
        t[0] += 600
        r.hit(ip, "bbbb2222")
    research = lambda ip: ip == "192.0.2.21"  # noqa: E731
    sig = r.analyze(info.get, research, set(), lambda fp: "Mac Chrome" if fp == "aaaa1111" else None)
    rel = [s for s in sig if "relay" in s["signals"]]
    assert len(rel) == 1 and rel[0]["key"] == "fp:aaaa1111" and rel[0]["nips"] == 4 and rel[0]["tool"] == "Mac Chrome"
    assert {n["name"]: n["n"] for n in rel[0]["nets"]} == {"China Mobile": 2, "Zenlayer Inc": 1, "Speakeasy DSL": 1}
    assert {n["name"]: n["kind"] for n in rel[0]["nets"]} == {"China Mobile": "isp", "Zenlayer Inc": "cloud", "Speakeasy DSL": "isp"}
    assert rel[0]["span"] <= rc.RELAY_WINDOW
    assert rc.net_kind(info["192.0.2.20"]) == "vpn" and rc.net_kind(None, tor=True) == "tor" and rc.net_kind({"org": "x"}, research=True) == "research"
    assert rc.net_kind({"org": "ChinaUnicom Hostmaster"}) == "isp"
    r.see("203.0.113.50", "probe", "/")
    assert r.mix(info.get, research)["isp"] >= 2 and r.mix(lambda ip: None, research).get("tor") == 1
    r.save(force=True)
    assert len(rc.Recon(tmp_path).hits) == 7


def test_host_diff():
    base = {"keys": {"/home/nan/.ssh/authorized_keys": ["me abc"]}, "users": ["nan", "root"], "sudo": {"/etc/sudoers": "1"},
            "ports": ["tcp 22", "tcp 8443"], "cron": {}, "units": {"a.service": "1"}, "container": [], "self": "s1"}
    same = dict(base, ports=["tcp 22"])  # 8443 部署時短暫關掉
    assert host_diff(base, same, {"tcp 22", "tcp 8443"}) == []
    cur = dict(base, keys={"/home/nan/.ssh/authorized_keys": ["me abc", "evil def"]}, users=["nan", "root", "bob"], ports=["tcp 22", "tcp 8443", "tcp 4444"],
               cron={"/var/spool/cron/crontabs/nan": "x"}, units={"a.service": "2"}, container=["A /tmp2/x"], self="s2")
    out = host_diff(base, cur, {"tcp 22", "tcp 8443"})
    titles = [t for t, *_ in out]
    assert titles == ["樹莓派多了一把 SSH 金鑰", "樹莓派多了能登入的帳號", "樹莓派多了排程", "樹莓派的系統服務被改了", "樹莓派多開了埠",
                      "App 的容器裡有檔案被改了", "檢查樹莓派的那支程式被改了"]
    assert [lv for *_, lv in out] == ["high", "high", "mid", "mid", "high", "high", "high"]  # 對外的新埠算嚴重
    assert [it for _, _, it, _ in out] == [[], [], ["/var/spool/cron/crontabs/nan"], ["a.service"], ["tcp 4444"], [], ["self"]]
    assert host_diff(base, dict(base, ports=["tcp 22", "tcp 4173 本機"]), {"tcp 22"})[0][3] == "mid"  # 只開在本機的


def _client(mod, addr, base):
    async def app(scope, receive, send):
        await mod.app({**scope, "client": addr}, receive, send)
    return TestClient(app, base_url=base)


def test_api_tripwire_and_hidden_code(app_module, monkeypatch):
    m = app_module
    monkeypatch.setattr(m.remotemod, "is_outside", lambda h, *a: h == OUT[0])
    monkeypatch.setattr(m.remote, "sync_host", lambda: RP)
    monkeypatch.setattr(m.guardmod, "SLOW_SUSPECT", 0.0)
    monkeypatch.setattr(m.guardmod, "SLOW_BANNED", 0.0)
    monkeypatch.setattr(m.guardmod, "lookup", lambda ip, *a: {"country": "ZZ"})
    added = []
    monkeypatch.setattr(m.hub.secwatch, "add", lambda *a, **k: added.append(a) or True)
    monkeypatch.setitem(m._public_assets_cache, "v", {"/assets/index-a.js"})
    out = _client(m, OUT, f"https://{RP}:9443")
    home = _client(m, HOME, "https://10.0.2.77:8443")
    r = out.get(rc.TRIP_PATHS[1])
    assert r.status_code == 401 and added[-1][0] == "tripwire" and "外面的 203.0.113.9" in added[-1][3]
    assert m.recon.src[OUT[0]]["trip"] is True
    home.get(rc.TRIP_PATHS[0])
    assert added[-1][0] == "tripwire" and "家裡的" in added[-1][3]
    # 外面還沒登入：登入頁以外的程式不給
    assert out.get("/assets/inside-b.js").status_code == 404
    assert m.recon.src[OUT[0]].get("app") is True
    assert home.get("/assets/inside-b.js").status_code != 401  # 家裡照常（檔案不存在就 404，但不擋）
    # 沒有任何通行證、不是畫面送的，卻叫 App 真的有的位址
    m.recon.src.clear()
    out.get("/api/devices")
    assert m.recon.src[OUT[0]].get("app") is True
    m.recon.src.clear()
    out.get("/api/no-such-thing")
    assert not m.recon.src[OUT[0]].get("app")  # 亂猜的不算
    m.recon.src.clear()
    out.get("/api/devices", headers={"X-Hub-App": "1"})
    assert not m.recon.src[OUT[0]].get("app")
