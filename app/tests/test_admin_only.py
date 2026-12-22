"""管理用的頁面（安全、網路、裝置權限、系統）只能在家裡或 VPN 用；外面就算按過指紋也不給。"""

import pytest

pytest.importorskip("fastapi")

from tests.test_passkey import HOME, OUT, enroll, mk, mod, paired  # noqa: E402,F401


def test_admin_paths(mod):
    admin_only = mod.admin_only
    for p in ["/api/secwatch", "/api/secwatch/notes", "/api/guard/stats", "/api/evidence.csv", "/api/net",
              "/api/net/devices/aa", "/api/devices/x/allow", "/api/remote", "/api/assistant", "/api/tls", "/api/backup",
              "/api/kasa/auth", "/api/matter/qr.svg", "/api/netwatch/accept", "/api/trap", "/api/recon"]:
        assert admin_only(p), p
    for p in ["/api/state", "/api/events", "/api/plugs/x", "/api/cameras", "/api/assistant/chat", "/api/tls/ca.crt",
              "/api/net/plug-health", "/api/auth", "/api/passkeys/auth", "/api/settings", "/api/network", "/api/guardx"]:
        assert not admin_only(p), p


def test_outside_gets_everyday_but_not_admin(mod):
    home, token, _dev = paired(mod, HOME)
    enroll(home)  # 登記時按過指紋，外面算驗過
    out = mk(mod, OUT)
    out.cookies.set("plughub_token", token)
    assert out.get("/api/state").status_code == 200
    r = out.get("/api/secwatch")
    assert r.status_code == 403 and r.json()["admin"] is True
    assert out.get("/api/remote").status_code == 403
    assert out.put("/api/assistant", json={}).status_code == 403
    assert home.get("/api/secwatch").status_code == 200  # 在家照常
    assert home.get("/api/remote").status_code == 200


def test_stranger_still_gets_401_not_a_hint(mod):
    stranger = mk(mod, OUT)
    r = stranger.get("/api/secwatch")
    assert r.status_code == 401 and "admin" not in r.json()


def test_routerfw_unblock(mod):
    """安全頁「自動防禦」的解除：拿掉 Claude 自動封鎖的來源，之後不再封；那一筆紀錄標上已解除。"""
    home, _token, _dev = paired(mod, HOME)
    mod.fw.ai_add("45.61.187.99", "路由器擋下外面對樹莓派的攻擊", 1797000000)
    mod.hub.secwatch.add("router", "k-unblock", "t", "d", src="45.61.187.99")
    mod.hub.secwatch.s["findings"][-1]["block"] = {"ip": "45.61.187.99", "t": 1, "days": 30}
    assert home.post("/api/routerfw/unblock", json={"ip": "8.8.8.8"}).status_code == 404
    d = home.post("/api/routerfw/unblock", json={"ip": "45.61.187.99"}).json()
    assert d["ai_block"] == [] and d["ai_allow"] == ["45.61.187.99"]
    assert mod.hub.secwatch.s["findings"][-1]["block"]["off"]
    assert not mod.fw.ai_add("45.61.187.99", "又來", 1797000001)


def test_routerfw_manual_block(mod, monkeypatch):
    home, _token, _dev = paired(mod, HOME)
    sent = []

    async def run_cmd(cmd, timeout=30):
        sent.append(cmd)
        return ""
    monkeypatch.setattr(mod.hub.router, "run_cmd", run_cmd)
    monkeypatch.setattr(type(mod.hub.router), "configured", property(lambda self: True))
    monkeypatch.setattr(mod, "_fw_family", lambda now: [])
    assert home.post("/api/routerfw/block", json={"net": "10.0.0.0/8"}).status_code == 400
    d = home.post("/api/routerfw/block", json={"net": "43.224.224.214/22", "why": "攻擊台灣網站"}).json()
    assert d["manual"][0]["net"] == "43.224.224.0/22" and "add hc_block 43.224.224.0/22" in sent[-1]
    d = home.post("/api/routerfw/unblock", json={"net": "43.224.224.0/22"}).json()
    assert d["manual"] == [] and "del hc_block" in sent[-1]
    out = mk(mod, OUT)
    assert out.post("/api/routerfw/block", json={"net": "43.224.224.0/22"}).status_code in (401, 403)


def test_fw_watch_notifies_device(mod, monkeypatch):
    import asyncio
    import time as _t
    now = _t.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))
    log = ["Dec 21 11:00:00 kernel: HC_OUT IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:b0:4f:13:d5:04:97:08:00 SRC=10.0.2.50 DST=6.6.6.6 LEN=60 PROTO=TCP SPT=1 DPT=443 W"]

    async def run_cmd(cmd, timeout=30):
        return "\n".join(log)
    monkeypatch.setattr(mod.hub.router, "run_cmd", run_cmd)
    sent = []
    monkeypatch.setattr(mod.hub.notifier, "send", lambda *a: sent.append(a))
    mod.fw.s.update(hits=[], hit_seen=0, hit_notified={})
    asyncio.run(mod._fw_watch_once(now - 3500))
    assert not sent  # 第一次只記下來
    log.append("Dec 21 11:59:00 kernel: HC_OUT IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:b0:4f:13:d5:04:97:08:00 SRC=10.0.2.50 DST=6.6.6.6 LEN=60 PROTO=TCP SPT=1 DPT=443 W")
    log.append("Dec 21 11:59:10 kernel: HC_JET IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:3c:6d:66:1e:b0:55:08:00 SRC=10.0.2.60 DST=9.9.9.1 LEN=76 PROTO=UDP SPT=1 DPT=123 L")
    asyncio.run(mod._fw_watch_once(now))
    assert len(sent) == 1 and "想連壞位址" in sent[0][0] and "6.6.6.6" in sent[0][1]  # 對時被擋不通知


def test_fw_watch_first_empty_then_notifies(mod, monkeypatch):
    import asyncio
    import time as _t
    now = _t.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))
    log = []

    async def run_cmd(cmd, timeout=30):
        return "\n".join(log)
    monkeypatch.setattr(mod.hub.router, "run_cmd", run_cmd)
    sent = []
    monkeypatch.setattr(mod.hub.notifier, "send", lambda *a: sent.append(a))
    mod.fw.s.update(hits=[], hit_seen=0, hit_notified={})
    asyncio.run(mod._fw_watch_once(now))
    log.append("Dec 21 12:00:30 kernel: HC_OUT IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:b0:4f:13:d5:04:97:08:00 SRC=10.0.2.50 DST=6.6.6.6 LEN=60 PROTO=TCP SPT=1 DPT=443 W")
    asyncio.run(mod._fw_watch_once(now + 60))
    assert len(sent) == 1


def test_intel_api(mod, monkeypatch):
    home, _token, _dev = paired(mod, HOME)
    monkeypatch.setattr(mod, "_fw_family", lambda now: [])
    d = home.get("/api/intel?days=7").json()
    assert d["days"] == 7 and "stats" in d and d["abuse_on"] is False
    out = mk(mod, OUT)
    assert out.get("/api/intel").status_code in (401, 403)

    def bad(*a):
        raise RuntimeError("401 Unauthorized")
    monkeypatch.setattr(mod.intelmod, "_abuse_get", bad)
    assert home.put("/api/intel/abuseipdb", json={"key": "nope"}).status_code == 400
    monkeypatch.setattr(mod.intelmod, "_abuse_get", lambda *a: {"data": {}})
    assert home.put("/api/intel/abuseipdb", json={"key": "good"}).json()["abuse_on"] is True
    assert home.put("/api/intel/abuseipdb", json={"key": ""}).json()["abuse_on"] is False


def test_decoy_ports_not_alarming():
    from plughub import secwatch
    assert {"tcp 12222", "tcp 12323", "tcp 18080"} <= secwatch.DECOY_PORTS


def test_intel_analyze_notifies_only_home(mod, monkeypatch):
    import asyncio
    from plughub import secai
    mod.intel.s.update(ai_seen=[], ai_at=0, analyses=[])
    monkeypatch.setattr(mod.intel, "novel", lambda since: [{"key": "p:/asus/cgi", "what": "網址", "svc": "http", "path": "/asus/cgi", "n": 2, "ips": 1}])
    sent = []
    monkeypatch.setattr(mod.hub.notifier, "send", lambda *a: sent.append(a))

    async def fake(assistant, new, home):
        assert "/asus/cgi" in new and "ASUS" in home
        return {"summary": "有人試 ASUS 路由器的漏洞", "items": [{"key": "p:/asus/cgi", "meaning": "ASUS 漏洞", "severity": "home"}],
                "notify": True, "notify_text": "有人在試 ASUS 路由器的漏洞，確認韌體是最新的"}, 0.01
    monkeypatch.setattr(secai, "analyze", fake)
    rec = asyncio.run(mod._intel_analyze(1_800_000_000.0))
    assert rec["items"][0]["severity"] == "home" and len(sent) == 1 and "ASUS" in sent[0][1]
    assert "p:/asus/cgi" in mod.intel.s["ai_seen"]
    monkeypatch.setattr(mod.intel, "novel", lambda since: [])
    assert asyncio.run(mod._intel_analyze(1_800_010_000.0)) is None  # 沒有新東西不問


def test_intel_map_api(mod, monkeypatch):
    home, _token, _dev = paired(mod, HOME)
    monkeypatch.setattr(mod, "_fw_family", lambda now: [])
    assert home.get("/api/intel/map?days=7").json()["points"] == []
    assert mk(mod, OUT).get("/api/intel/map").status_code in (401, 403)
