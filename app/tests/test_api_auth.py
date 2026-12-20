"""API 要先配對：沒配對的裝置不能開關、改設定。"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(app_module):
    # 不用 with：不跑 lifespan（不找插座、不開背景工作）
    return TestClient(app_module.app, base_url="http://hub:8100")


def test_unpaired_is_rejected(client):
    for method, path in [("GET", "/api/state"), ("POST", "/api/off"), ("PUT", "/api/settings"),
                         ("POST", "/api/assistant/chat"), ("GET", "/matterbridge"), ("POST", "/api/auth/code")]:
        r = client.request(method, path, json={})
        assert r.status_code == 401, (method, path)
        assert r.json()["unpaired"] is True


def test_open_endpoints(client):
    r = client.get("/api/auth")
    assert r.status_code == 200 and r.json()["paired"] is False
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True
    # 網頁本身不用配對（才能顯示配對畫面）
    assert client.get("/").status_code == 200


def test_pair_flow(app_module, client):
    code = app_module.auth.new_code()
    r = client.post("/api/auth/pair", json={"code": "999999" if code != "999999" else "000000"})
    assert r.status_code == 403
    r = client.post("/api/auth/pair", json={"code": code, "name": "測試"})
    assert r.status_code == 200
    assert "plughub_token" in r.cookies
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/auth").json()["paired"] is True
    devices = client.get("/api/auth/devices").json()["devices"]
    assert [d["name"] for d in devices] == ["測試"] and devices[0]["current"]
    # 移除自己之後就不能用了
    assert client.delete(f"/api/auth/devices/{devices[0]['id']}").status_code == 200
    assert client.get("/api/auth/devices").status_code == 401


def test_bearer_token(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.clear()
    r = client.post("/api/auth/code", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and len(r.json()["code"]) == 6


def test_cross_site_post_blocked(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.post("/api/auth/code", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/auth/code", headers={"Origin": "http://hub:8100"})
    assert r.status_code == 200


def test_send_code_rate_limited(app_module, client, monkeypatch):
    sent = []
    monkeypatch.setattr(app_module.hub.notifier, "send", lambda *a, **k: sent.append(a))
    assert client.post("/api/auth/send-code").status_code == 200
    assert client.post("/api/auth/send-code").status_code == 429
    assert len(sent) == 1 and sent[0][0] == "配對碼"


def test_local_needs_no_pairing(app_module, client, monkeypatch):
    """樹莓派本機（Matterbridge 外掛、nginx）不用配對。"""
    monkeypatch.setattr(app_module, "_is_local", lambda request: True)
    assert client.post("/api/auth/code").status_code == 200


def test_family_phone_needs_no_pairing(app_module, client, monkeypatch):
    """「誰在家」登記的家人手機、勾了「不用配對」的平板，自動認得。"""
    macs = {"testclient": None}
    monkeypatch.setattr(app_module, "_mac_of", lambda ip: macs.get(ip))
    assert client.get("/api/auth/devices").status_code == 401

    app_module.store.data["people"] = [{"id": "m", "name": "媽媽", "macs": ["AA:BB:CC:00:00:01"]}]
    macs["testclient"] = "AA:BB:CC:00:00:01"
    assert client.get("/api/auth").json()["paired"] is True
    r = client.get("/api/auth/devices").json()
    assert r["trusted"] == [{"mac": "AA:BB:CC:00:00:01", "name": "媽媽的手機", "online": False, "current": True}]

    macs["testclient"] = "AA:BB:CC:00:00:02"  # 客人的手機
    assert client.get("/api/auth/devices").status_code == 401
    app_module.store.data["net_devices"]["AA:BB:CC:00:00:02"] = {"label": "客廳平板", "trusted": True}
    assert client.get("/api/auth/devices").status_code == 200


def test_arp_lookup(app_module, tmp_path, monkeypatch):
    arp = tmp_path / "arp"
    arp.write_text(
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "10.0.2.50        0x1         0x2         aa:bb:cc:dd:ee:ff     *        eth0\n"
        "10.0.2.51        0x1         0x0         00:00:00:00:00:00     *        eth0\n"
    )
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(arp if p == "/proc/net/arp" else p, *a, **k))
    assert app_module._arp_mac("10.0.2.50") == "AA:BB:CC:DD:EE:FF"
    assert app_module._arp_mac("10.0.2.51") is None


def test_home_layout(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    app_module.store.data["rooms"] = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]
    put = lambda lay: client.put("/api/settings", json={"home_layout": lay})  # noqa: E731
    # 不認得的區域、重複的、超過欄數的都丟掉
    assert put({"3": [["b", "x", "b"], ["_none"], [], ["a"]], "1": [["a"]], "99": [["a"]]}).status_code == 200
    assert app_module.store.data["settings"]["home_layout"] == {"3": [["b"], ["_none"], []]}
    put({"4": [["a"], ["b"], [], []]})
    assert set(app_module.store.data["settings"]["home_layout"]) == {"3", "4"}
    put({"3": None})  # 這個欄數恢復自動排列
    assert set(app_module.store.data["settings"]["home_layout"]) == {"4"}
    put(None)
    assert "home_layout" not in app_module.store.data["settings"]


def test_home_side(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    assert client.put("/api/settings", json={"home_side": ["next", "x", "people", "next"]}).status_code == 200
    assert app_module.store.data["settings"]["home_side"] == ["next", "people", "ask", "energy"]
    client.put("/api/settings", json={"home_side": None})
    assert "home_side" not in app_module.store.data["settings"]


def test_floorplan_room_shape(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    L = [[0, 0], [200, 0], [200, 100], [100, 100], [100, 200], [0, 200]]  # L 形
    r = client.put("/api/floorplan", json={"w": 1000, "h": 600, "rooms": [
        {"id": "a", "name": "A", "x": 5, "y": 5, "w": 50, "h": 50, "pts": L},
        {"id": "b", "name": "B", "x": 300, "y": 0, "w": 100, "h": 100, "pts": [[0, 0], [1, 1], [2, 2], [3, 3]]},  # 四個點 = 長方形，不存
    ]})
    assert r.status_code == 200
    a, b = r.json()["rooms"]
    assert a["pts"] == L and (a["x"], a["y"], a["w"], a["h"]) == (0, 0, 200, 200)
    assert "pts" not in b and b["w"] == 100


def test_floorplan_walls_doors(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={
        "walls": [{"id": "w1", "x1": 0, "y1": 0, "x2": 300, "y2": 0}, "壞的"],
        "doors": [{"id": "d1", "wall": "w1", "t": 0.5, "w": 75, "flip": 2}, {"id": "d2", "wall": "沒有這道牆", "t": 0.5, "w": 75},
                  {"id": "n1", "wall": "w1", "t": 0.2, "w": 100, "kind": "fwin"}, {"id": "n2", "wall": "w1", "t": 0.8, "w": 60, "kind": "亂寫"}],
    })
    assert r.status_code == 200
    fp = r.json()
    assert [x["id"] for x in fp["walls"]] == ["w1"]
    assert fp["doors"] == [{"id": "d1", "wall": "w1", "t": 0.5, "w": 75, "flip": 2},
                           {"id": "n1", "wall": "w1", "t": 0.2, "w": 100, "flip": 0, "kind": "fwin"},
                           {"id": "n2", "wall": "w1", "t": 0.8, "w": 60, "flip": 0}]


def test_sensing_rooms_and_replay(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.get("/api/sensing")
    assert r.status_code == 200 and "rooms" in r.json()
    r = client.get("/api/sensing/replay?hours=2")
    assert r.status_code == 200
    d = r.json()
    assert d["n"] == 24 and d["bucket"] == 300


def test_motion_rules_validation(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    app_module.store.data["floorplan"]["rooms"] = [{"id": "r1", "name": "走道", "x": 0, "y": 0, "w": 10, "h": 10}]
    plug = "p-test"
    app_module.hub.plugs[plug] = object()
    rules = [{"room": "r1", "plug": plug, "start": "23:00", "end": "06:00", "off_min": 999},
             {"room": "沒有", "plug": plug}, {"room": "r1", "plug": plug, "start": "25:00", "end": "06:00"}]
    r = client.put("/api/motion-rules", json={"rules": rules})
    assert r.status_code == 200
    got = r.json()["rules"]
    del app_module.hub.plugs[plug]
    assert len(got) == 2 and got[0]["off_min"] == 120 and got[0]["start"] == "23:00"
    assert got[1]["start"] == "" and got[1]["end"] == ""  # 時間不對 → 整天


def test_motion_rules_engine(app_module, monkeypatch):
    import asyncio
    import types

    hub = app_module.hub
    plug = types.SimpleNamespace(id="p-eng", online=True, is_on=False)
    hub.plugs["p-eng"] = plug
    calls = []

    async def fake_power(pid, on, force=False):
        calls.append(on)
        plug.is_on = on

    monkeypatch.setattr(hub, "set_power", fake_power)
    monkeypatch.setattr(hub, "_spawn", lambda coro: asyncio.run(coro))
    app_module.store.data["people"] = []
    app_module.store.data["motion_rules"] = [{"id": "m1", "room": "r1", "plug": "p-eng", "start": "", "end": "", "off_min": 2, "enabled": True}]
    hot, quiet = {"r1": {"score": 1.5}}, {"r1": {"score": 0.0}}
    try:
        hub._motion_rules(hot, 1000)
        assert calls == [True] and hub._mrule["m1"]["own"]
        hub._motion_rules(quiet, 1060)  # 才 1 分鐘：不關
        assert calls == [True]
        hub._motion_rules(quiet, 1121)  # 超過 2 分鐘沒動靜：關
        assert calls == [True, False] and not hub._mrule["m1"]["own"]
        hub._motion_rules(hot, 1200)
        assert calls == [True, False, True]
        plug.is_on = False  # 有人自己關掉
        hub._motion_rules(hot, 1210)  # 交還控制；還在動也不馬上再開
        hub._motion_rules(hot, 1250)
        assert calls == [True, False, True]
        hub._motion_rules(quiet, 1400)  # 安靜超過 2 分鐘：解除
        hub._motion_rules(hot, 1410)  # 之後再有人走動 → 再開
        assert calls == [True, False, True, True]
        plug.is_on = True
        hub._mrule["m1"]["own"] = False  # 本來就開著（不是規則開的）：不會被關
        hub._motion_rules(quiet, 5000)
        assert calls[-1] is True
    finally:
        del hub.plugs["p-eng"]
        app_module.store.data["motion_rules"] = []


def test_floorplan_room_label(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={"rooms": [{"id": "a", "name": "客廳", "x": 0, "y": 0, "w": 200, "h": 100, "label": [50, 999]},
                                                     {"id": "b", "name": "廚房", "x": 0, "y": 0, "w": 200, "h": 100, "label": "壞的"}]})
    rooms = r.json()["rooms"]
    assert rooms[0]["label"] == [50, 100] and "label" not in rooms[1]


def test_floorplan_objects(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={"objs": [
        {"id": "o1", "kind": "sofa", "name": "L 型沙發", "x": 300, "y": 200, "w": 2.4, "d": 0.9, "h": 0.8, "rot": 90},
        {"id": "o2", "x": 99999, "y": -5, "w": 99, "d": 0, "h": 0.5, "rot": 400}, "壞的"]})
    assert r.status_code == 200
    objs = r.json()["objs"]
    assert objs[0] == {"id": "o1", "kind": "sofa", "name": "L 型沙發", "x": 300, "y": 200, "w": 2.4, "d": 0.9, "h": 0.8, "rot": 90, "z": 0, "plug": None, "manual": False, "watts": None, "cct": None, "cast": None}
    assert len(objs) == 2 and objs[1]["kind"] == "box" and objs[1]["w"] == 10 and objs[1]["d"] == 0.1 and objs[1]["y"] == 0 and objs[1]["rot"] == 359
    # 沒帶 objs 的存檔（舊版畫面）不會把家具清掉
    assert len(client.put("/api/floorplan", json={"meters": 12}).json()["objs"]) == 2
    r = client.put("/api/floorplan", json={"objs": [{"id": "tv", "kind": "tv", "x": 10, "y": 10, "w": 1.25, "d": 0.08, "h": 0.72, "z": 1.0}]})
    assert r.json()["objs"][0]["z"] == 1.0  # 釘在牆上的電視：離地 1 公尺


def test_floorplan_window_heights(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={"walls": [{"id": "w1", "x1": 0, "y1": 0, "x2": 300, "y2": 0}], "doors": [
        {"id": "a", "wall": "w1", "t": 0.2, "w": 100, "kind": "win", "z": 1.8, "h": 0.4},
        {"id": "b", "wall": "w1", "t": 0.5, "w": 100, "kind": "win"},
        {"id": "c", "wall": "w1", "t": 0.8, "w": 75, "z": 1.0, "h": 1.0}]})
    a, b, c = r.json()["doors"]
    assert (a["z"], a["h"]) == (1.8, 0.4)  # 氣窗
    assert "z" not in b and "h" not in b  # 沒填：用預設
    assert "z" not in c and c["h"] == 1.0  # 門只有高度，沒有離地
    assert client.put("/api/floorplan", json={"ceil": 2.8}).json()["ceil"] == 2.8
    assert client.put("/api/floorplan", json={"meters": 12}).json()["ceil"] == 2.8  # 沒帶就不動


def test_floorplan_wall_height(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={"walls": [{"id": "w1", "x1": 0, "y1": 0, "x2": 300, "y2": 0, "h": 1.1}, {"id": "w2", "x1": 0, "y1": 0, "x2": 0, "y2": 300, "h": None}]})
    a, b = r.json()["walls"]
    assert a["h"] == 1.1 and "h" not in b  # 女兒牆 110 公分；另一道到天花板


def test_floorplan_wall_thickness(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    r = client.put("/api/floorplan", json={"walls": [{"id": "w1", "x1": 0, "y1": 0, "x2": 300, "y2": 0, "th": 0.24}, {"id": "w2", "x1": 0, "y1": 0, "x2": 0, "y2": 300, "th": 5}, {"id": "w3", "x1": 0, "y1": 9, "x2": 9, "y2": 300}]})
    a, b, c = r.json()["walls"]
    assert a["th"] == 0.24 and b["th"] == 0.6 and "th" not in c  # 太厚的夾在 60 公分；沒填就用預設


def test_floorplan_drops_zero_length_wall(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    # 拖出畫布的牆兩端會被壓到同一點：這種牆丟掉，上面的門也一起
    r = client.put("/api/floorplan", json={"walls": [{"id": "w1", "x1": 0, "y1": 0, "x2": 300, "y2": 0}, {"id": "w2", "x1": 538, "y1": 9000, "x2": 538, "y2": 9900}],
                                           "doors": [{"id": "d1", "wall": "w2", "t": 0.5, "w": 70}]})
    assert [w["id"] for w in r.json()["walls"]] == ["w1"] and r.json()["doors"] == []


def test_cookie_rotates_via_api(app_module, client):
    token, dev = app_module.auth.pair(app_module.auth.new_code())
    dev["issued"] -= app_module.authmod.ROTATE_AFTER + 10
    client.cookies.set("plughub_token", token)
    r = client.get("/api/auth/devices")
    assert r.status_code == 200
    new = r.cookies.get("plughub_token")
    assert new and new != token
    assert app_module.auth.check(new)["id"] == dev["id"]
    # 再用一次新的：不會又換
    client.cookies.clear()
    client.cookies.set("plughub_token", new)
    assert "plughub_token" not in client.get("/api/auth/devices").cookies


def test_bearer_token_not_rotated(app_module, client):
    token, dev = app_module.auth.pair(app_module.auth.new_code())
    dev["issued"] -= app_module.authmod.ROTATE_AFTER + 10
    client.cookies.clear()
    r = client.get("/api/auth/devices", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and "set-cookie" not in r.headers


def test_link_two_records_of_one_device(app_module, client):
    token, home = app_module.auth.pair(app_module.auth.new_code(), "Android 手機")
    _t, url = app_module.auth.pair(app_module.auth.new_code(), "Pixel")
    _t, other = app_module.auth.pair(app_module.auth.new_code(), "DELL")
    client.cookies.set("plughub_token", token)
    assert client.patch(f"/api/auth/devices/{url['id']}", json={"from": url["id"]}).status_code == 400  # 不能跟自己合
    assert client.patch(f"/api/auth/devices/{url['id']}", json={"from": "nope"}).status_code == 400
    assert client.patch(f"/api/auth/devices/{url['id']}", json={"from": home["id"]}).status_code == 200
    assert {d["id"]: d["from"] for d in client.get("/api/auth/devices").json()["devices"]}[url["id"]] == home["id"]
    assert client.patch(f"/api/auth/devices/{other['id']}", json={"from": home["id"]}).status_code == 200  # 三筆也可以是同一台
    assert client.patch(f"/api/auth/devices/{home['id']}", json={"from": other["id"]}).status_code == 400  # 不能繞成一圈
    assert client.patch(f"/api/auth/devices/{other['id']}", json={"from": None}).status_code == 200
    assert client.patch(f"/api/auth/devices/{url['id']}", json={"from": None}).status_code == 200  # 拆開
    assert app_module.auth.devices[1]["from"] is None


def test_room_name_stays_in_sync_between_plugs_and_map(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)
    store = app_module.store
    room = store.add_room("客廳")
    shape = {"id": room["id"], "name": "客廳", "x": 10, "y": 10, "w": 200, "h": 150}
    extra = {"id": "rmx", "name": "走道", "x": 300, "y": 10, "w": 100, "h": 100}  # 只有地圖上有的房間
    assert client.put("/api/floorplan", json={"rooms": [shape, extra]}).status_code == 200
    # 改插座那邊的名字：地圖跟著改
    assert client.patch(f"/api/rooms/{room['id']}", json={"name": "大客廳"}).status_code == 200
    names = {r["id"]: r["name"] for r in store.data["floorplan"]["rooms"]}
    assert names == {room["id"]: "大客廳", "rmx": "走道"}
    # 在地圖上改名字：插座那邊跟著改；只有地圖上有的房間不受影響
    client.put("/api/floorplan", json={"rooms": [{**shape, "name": "起居室"}, {**extra, "name": "玄關"}]})
    assert store.room(room["id"])["name"] == "起居室"
    assert {r["id"]: r["name"] for r in store.data["floorplan"]["rooms"]} == {room["id"]: "起居室", "rmx": "玄關"}
    # 地圖送來舊名字（例如另一個分頁沒重新整理）：不會把插座那邊改回去
    client.patch(f"/api/rooms/{room['id']}", json={"name": "客廳"})
    client.put("/api/floorplan", json={"rooms": [{**shape, "name": "客廳"}, extra]})
    assert store.room(room["id"])["name"] == "客廳"


def test_router_mac_not_device(app_module, monkeypatch):
    """經過路由器轉進來的連線：ARP 上是路由器的 MAC，不能記成裝置的 MAC。"""
    app_module.store.data["settings"]["router"] = {"host": "10.0.2.1", "user": "x"}
    arp = {"10.0.2.1": "60:CF:84:41:27:D0", "10.0.2.50": "AA:BB:CC:DD:EE:FF", "10.0.2.60": "60:CF:84:41:27:D0"}
    monkeypatch.setattr(app_module, "_arp_mac", lambda ip: arp.get(ip))
    assert app_module._mac_of("10.0.2.1") is None
    assert app_module._mac_of("10.0.2.60") is None
    assert app_module._mac_of("10.0.2.50") == "AA:BB:CC:DD:EE:FF"
    app_module.auth.devices.append({"id": "x1", "name": "May", "mac": "60:CF:84:41:27:D0"})
    app_module.auth.devices.append({"id": "x2", "name": "Eric", "mac": "AA:BB:CC:DD:EE:FF"})
    app_module._drop_router_macs()
    assert "mac" not in app_module.auth.devices[-2]
    assert app_module.auth.devices[-1]["mac"] == "AA:BB:CC:DD:EE:FF"
