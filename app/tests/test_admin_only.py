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


def test_decoy_ports_not_alarming():
    from plughub import secwatch
    assert {"tcp 12222", "tcp 12323", "tcp 18080", "tcp 8444", "tcp 8101 本機"} <= secwatch.DECOY_PORTS
