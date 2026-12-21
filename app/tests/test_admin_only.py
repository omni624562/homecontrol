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
