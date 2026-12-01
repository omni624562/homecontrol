"""裝置：同一台的各種身分（配對記錄、網址那一筆、MAC）合成一列，權限都掛在它身上。"""

import pytest
from fastapi.testclient import TestClient

from plughub import devices as devmod

MAC_A, MAC_B = "AA:AA:AA:AA:AA:01", "BB:BB:BB:BB:BB:02"


def build(paired, trusted=None, owners=None, viewers=(), keys=(), me=None):
    return devmod.build(paired, trusted or {}, owners or {}, set(viewers), has_key=lambda i: i in keys,
                        pk_left=lambda d: d.get("left", 0), booting=lambda d: False, me=me)


def test_groups_by_link_and_mac():
    paired = [
        {"id": "a", "name": "放公司DELL", "created": 1, "last_seen": 5, "remote": True},
        {"id": "b", "name": "放公司DELL（網址）", "created": 9, "last_seen": 9, "remote": True, "from": "a", "left": 60, "push": {"x": 1}},
        {"id": "c", "name": "Android 手機", "created": 2, "last_seen": 3, "mac": MAC_A},
        {"id": "d", "name": "筆電", "created": 4, "last_seen": 4},
    ]
    out = build(paired, {MAC_A: "ERIC的手機", MAC_B: "客廳平板"}, {MAC_A: "ERIC"}, viewers={"a", f"mac:{MAC_A}"}, keys={"b"}, me="b")
    by = {d["name"]: d for d in out}
    assert set(by) == {"放公司DELL", "Android 手機", "筆電", "客廳平板"} and out[0]["name"] == "放公司DELL"  # 這台排最前面
    dell = by["放公司DELL"]
    assert dell["id"] == "a" and dell["ids"] == ["a", "b"] and dell["current"] and dell["key"] and dell["outside"] == "b"
    assert dell["remote"] and dell["view"] and dell["pk_left"] == 60 and dell["push"] and not dell["auto"]
    phone = by["Android 手機"]
    assert phone["owner"] == "ERIC" and phone["auto"] and phone["auto_fixed"] and phone["view"] and phone["ids"] == ["c", f"mac:{MAC_A}"]
    tablet = by["客廳平板"]
    assert not tablet["paired"] and tablet["auto"] and not tablet["auto_fixed"] and tablet["id"] == f"mac:{MAC_B}" and tablet["outside"] is None
    assert not by["筆電"]["mac"] and not by["筆電"]["view"]
    assert devmod.same("b", paired, {}) == {"a", "b"} and devmod.same(f"mac:{MAC_A}", paired, {MAC_A: "x"}) == {"c", f"mac:{MAC_A}"}
    assert devmod.same("zzz", paired, {}) == {"zzz"}
    # 沒人信任、也沒有配對記錄的 MAC 不會自己冒出來
    assert all(d["paired"] or d["auto"] for d in build(paired))


@pytest.fixture
def api(app_module, monkeypatch):
    monkeypatch.setattr(app_module.hub.notifier, "send", lambda *a, **k: None)
    token, me = app_module.auth.pair(app_module.auth.new_code(), "我的電腦")
    c = TestClient(app_module.app, base_url="https://hub:8443")
    c.cookies.set("plughub_token", token)
    app_module.hub.cameras.viewers = [me["id"]]
    return app_module, c, me


def test_api_one_row_three_permissions(api):
    mod, c, me = api
    _t, home = mod.auth.pair(mod.auth.new_code(), "Android 手機")
    _t, url = mod.auth.pair(mod.auth.new_code(), "Pixel")
    mod.auth.set_remote(url["id"], True)
    r = c.get("/api/devices").json()
    assert r["can_view"] is True and [d["name"] for d in r["devices"]][0] == "我的電腦" and len(r["devices"]) == 3

    # 合併：兩筆其實是同一支手機 → 一列，權限一致，名字用在外面用的那一筆
    r = c.patch(f"/api/devices/{home['id']}", json={"merge": url["id"]}).json()
    assert len(r["devices"]) == 2
    phone = next(d for d in r["devices"] if not d["current"])
    assert phone["name"] == "Pixel" and set(phone["ids"]) == {home["id"], url["id"]} and phone["remote"] is True
    assert home["remote"] is True and home["name"] == "Pixel"

    # 三個權限
    r = c.patch(f"/api/devices/{phone['id']}", json={"view": True, "name": "Pixel 11 Pro"}).json()
    phone = next(d for d in r["devices"] if not d["current"])
    assert phone["view"] is True and phone["name"] == "Pixel 11 Pro" and {home["id"], url["id"]} <= set(mod.hub.cameras.viewers)
    assert c.patch(f"/api/devices/{phone['id']}", json={"remote": False}).status_code == 200 and not url["remote"] and not home["remote"]
    assert c.patch(f"/api/devices/{phone['id']}", json={"auto": True}).status_code == 409  # 還不知道它的 MAC
    home["mac"] = MAC_A
    assert c.patch(f"/api/devices/{phone['id']}", json={"auto": True}).status_code == 200
    assert mod.store.data["net_devices"][MAC_A]["trusted"] is True
    phone = next(d for d in c.get("/api/devices").json()["devices"] if not d["current"])
    assert phone["auto"] is True and f"mac:{MAC_A}" in phone["ids"]
    assert c.patch(f"/api/devices/{phone['id']}", json={"view": False}).status_code == 200
    assert not {home["id"], url["id"], f"mac:{MAC_A}"} & set(mod.hub.cameras.viewers)

    # 拆開、移除
    assert len(c.patch(f"/api/devices/{phone['id']}", json={"split": True}).json()["devices"]) == 3
    c.patch(f"/api/devices/{home['id']}", json={"merge": url["id"]})
    r = c.delete(f"/api/devices/{url['id']}").json()
    assert [d["paired"] for d in r["devices"]] == [True, False]  # 配對沒了；還在「不用配對」所以留一列自動認得的
    assert {d["id"] for d in mod.auth.devices} == {me["id"]}
    assert c.delete(f"/api/devices/mac:{MAC_A}").status_code == 409
    assert c.delete("/api/devices/nope").status_code == 404


def test_api_view_permission_cannot_be_self_granted(api):
    mod, c, me = api
    token, other = mod.auth.pair(mod.auth.new_code(), "客人")
    guest = TestClient(mod.app, base_url="https://hub:8443")
    guest.cookies.set("plughub_token", token)
    assert guest.get("/api/devices").json()["can_view"] is False
    assert guest.patch(f"/api/devices/{other['id']}", json={"view": True}).status_code == 403
    # 也不能靠「跟能看的那台合併」拿到權限
    assert guest.patch(f"/api/devices/{other['id']}", json={"merge": me["id"]}).status_code == 403
    assert guest.patch(f"/api/auth/devices/{other['id']}", json={"from": me["id"]}).status_code == 403
    assert guest.post("/api/auth/invite", json={"base": "https://hub:8443", "view": True}).status_code == 403
    assert other["id"] not in mod.hub.cameras.viewers
    # 有權限的裝置可以幫它開
    assert c.patch(f"/api/devices/{other['id']}", json={"view": True}).status_code == 200
    assert guest.get("/api/devices").json()["can_view"] is True


def test_api_twin_shares_camera_permission(api):
    """換到網址那一筆是同一台裝置：看攝影機的權限跟著走（之前 DELL 在網址那邊看不到）。"""
    mod, c, me = api
    tok = mod.auth.handoff_new(me)
    new, twin = mod.auth.handoff_claim(tok)
    t = TestClient(mod.app, base_url="https://hub:8443")
    t.cookies.set("plughub_token", new)
    assert t.get("/api/devices").json()["can_view"] is True
    assert len(t.get("/api/devices").json()["devices"]) == 1


def test_api_camera_code_only_when_nobody_can_view(api):
    mod, c, me = api
    token, other = mod.auth.pair(mod.auth.new_code(), "客人")
    guest = TestClient(mod.app, base_url="https://hub:8443")
    guest.cookies.set("plughub_token", token)
    assert guest.post("/api/cameras/access/send-code").status_code == 409  # 平常：請有權限的裝置打開
    assert guest.post("/api/cameras/access/claim", json={"code": "123456"}).status_code == 409
    mod.hub.cameras.viewers = []
    assert guest.post("/api/cameras/access/send-code").status_code == 200  # 沒有任何裝置能看：救急
