"""認臉：三種判斷、挑登記用的臉、家人回家動作、要出門提醒、陌生人通知、登記、API（用假的辨識引擎）。"""
from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime

import numpy as np

from plughub import faces


def vec(i: int, noise: float = 0.0, seed: int = 0) -> np.ndarray:
    v = np.zeros(128, dtype=np.float32)
    v[i] = 1.0
    if noise:
        v += np.random.default_rng(seed).normal(0, noise, 128).astype(np.float32)
    return v / np.linalg.norm(v)


def face(feat, w=120, score=0.95):
    return {"w": w, "score": score, "clear": w >= faces.CLEAR_W and score >= faces.CLEAR_SCORE, "feat": feat, "box": (10, 10, w, w)}


def test_classify():
    assert faces.classify(face(vec(0)), ("dad", 0.7)) == ("known", "dad", 0.7)
    assert faces.classify(face(vec(0)), ("dad", 0.2)) == ("stranger", None, 0.2)
    assert faces.classify(face(vec(0), w=30), ("dad", 0.2)) == ("unclear", None, 0.2)  # 臉太小：不能說是陌生人


def test_gallery_match_and_pick(tmp_path):
    g = faces.Gallery(tmp_path)
    g.set("dad", "爸爸", "family", [vec(0), vec(0, 0.05, 1)])
    g.set("g-1", "阿姨", "guest", [vec(5)], notify=False)
    pid, sim = g.match(vec(0, 0.05, 2))
    assert pid == "dad" and sim > 0.5
    assert g.match(vec(9))[1] < faces.MATCH
    assert faces.Gallery(tmp_path).public()[1] == {"id": "g-1", "name": "阿姨", "kind": "guest", "samples": 1, "at": g.people["g-1"]["at"], "notify": False}
    cands = [(1.0, vec(0)), (0.9, vec(0)), (0.8, vec(1)), (0.5, vec(2))]
    picked = faces.pick_samples(cands, 3)
    assert len(picked) == 3 and float(np.dot(picked[0], picked[1])) < 0.97  # 一模一樣的不重複收


def test_face_log_prunes(tmp_path):
    log = faces.FaceLog(tmp_path)
    old = log.add({"kind": "stranger"}, b"jpg")
    assert log.thumb_path(old["id"]) is not None and log.thumb_path("../x") is None
    log.items[0]["t"] -= faces.LOG_KEEP_S + 1
    log.add({"kind": "family", "name": "爸爸"})
    assert [x["kind"] for x in log.items] == ["family"] and log.thumb_path(old["id"]) is None


class FakeEngine:
    def __init__(self):
        self.next: list = []

    def analyze(self, jpeg):
        return self.next

    @staticmethod
    def thumb(jpeg, box, size=160):
        return b"thumb"


def _hub(app_module, monkeypatch, role="entry"):
    hub = app_module.hub
    sent, ran, power = [], [], []
    monkeypatch.setattr(hub.notifier, "send", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(hub, "_presence_scene", lambda sid, why: ran.append((sid, why)))
    hub.spawned = []
    monkeypatch.setattr(hub, "_spawn", lambda coro: hub.spawned.append(coro))

    async def fake_power(pid, on, force=False):
        power.append((pid, on))

    async def fake_timer(pid, sec):
        power.append((pid, "timer", sec))

    monkeypatch.setattr(hub, "set_power", fake_power)
    monkeypatch.setattr(hub, "set_timer", fake_timer)
    monkeypatch.setattr(hub, "changed", lambda: asyncio.sleep(0))
    hub.face_engine = FakeEngine()
    hub.cameras.list = [{"id": "gate", "name": "大門口", "host": "10.0.0.6", "enabled": True, "alert": True, "faces": True, "role": role, "room": None, "light": None}]
    hub.cameras.state["gate"] = {"person": True}
    hub.store.data["people"] = [{"id": "dad", "name": "爸爸", "macs": []}, {"id": "mom", "name": "媽媽", "macs": []}]
    hub.gallery.people = {}
    hub.gallery.set("dad", "爸爸", "family", [vec(0)])
    return hub, sent, ran, power


def tick(hub, faces_now, now):
    hub.cameras.frames = {"gate": b"jpeg"}
    hub.face_engine.next = faces_now
    asyncio.run(hub._face_tick(hub.cameras.list, now))
    while hub.spawned:
        asyncio.run(hub.spawned.pop(0))


def test_family_arrival_only_notifies(app_module, monkeypatch):
    """門口認出家人：只負責「回家時通知」；要開什麼改在「回家自動開」（用 Wi-Fi 判斷）。"""
    hub, sent, ran, _ = _hub(app_module, monkeypatch)
    monkeypatch.setattr(hub.store, "scene", lambda sid: {"id": sid, "name": sid} if sid else None)
    hub.store.data["settings"]["face_actions"] = {"dad": {"notify": True}}
    now = time.time()
    hub._presence = {"dad": {"home": False, "since": now - 9999}, "mom": {"home": False, "since": now - 9999}}
    tick(hub, [face(vec(0, 0.02, 3))], now)  # 很像：不用等手機
    assert ran == [] and "爸爸回到家了" in sent[-1][0]
    assert hub.face_log.items[-1]["kind"] == "family"
    n = len(sent)
    tick(hub, [face(vec(0, 0.02, 4))], now + 5)  # 同一次不重複
    assert len(sent) == n


def test_weak_match_waits_for_phone(app_module, monkeypatch):
    hub, sent, ran, _ = _hub(app_module, monkeypatch)
    hub.store.data["settings"]["face_actions"] = {"dad": {"notify": True}}
    now = time.time()
    hub._presence = {"dad": {"home": False, "since": now - 9999}, "mom": {"home": False, "since": now - 9999}}
    weak = vec(0) * 0.42 + vec(7) * np.sqrt(1 - 0.42 ** 2)  # 相似度 0.42：像，但不夠確定
    tick(hub, [face(weak.astype(np.float32))], now)
    assert sent == [] and "dad" in hub._visits["gate"]["maybe"]
    hub._presence["dad"] = {"home": True, "since": now}  # 手機連上了 → 就是他
    tick(hub, [face(weak.astype(np.float32))], now + 3)
    assert "爸爸回到家了" in sent[-1][0]


def test_leave_reminder_when_last_one(app_module, monkeypatch):
    hub, sent, _, _ = _hub(app_module, monkeypatch)
    import types
    hub.plugs["tv"] = types.SimpleNamespace(id="tv", online=True, is_on=True, kasa_name="電視", rssi=None, device_key="tv", offline_since=None)
    hub.store.meta("tv")
    now = time.time()
    hub._presence = {"dad": {"home": True, "since": now - 3600}, "mom": {"home": False, "since": now - 3600}}
    tick(hub, [face(vec(0))], now)
    assert "爸爸要出門了嗎" in sent[-1][0] and "電視" in sent[-1][1]


def test_stranger_at_gate_needs_linger_and_wakes_light_at_night(app_module, monkeypatch):
    hub, sent, _, power = _hub(app_module, monkeypatch)
    import types
    hub.plugs["lamp"] = types.SimpleNamespace(id="lamp", online=True, is_on=False, kasa_name="門口燈", rssi=None, device_key="lamp", offline_since=None)
    hub.cameras.list[0]["light"] = "lamp"
    monkeypatch.setattr(hub, "face_slot", lambda when=None: "late")
    now = time.time()
    hub._presence = {"dad": {"home": True, "since": now - 3600}, "mom": {"home": True, "since": now - 3600}}
    tick(hub, [face(vec(20))], now)
    tick(hub, [face(vec(20))], now + 10)
    assert sent == []  # 還不到 30 秒：路人經過
    tick(hub, [face(vec(20))], now + faces_linger(app_module))
    assert sent and "半夜" in sent[-1][0] and sent[-1][2] == "urgent"
    assert ("lamp", True) in power and ("lamp", "timer", 300) in power
    item = hub.face_log.items[-1]
    assert item["kind"] == "stranger" and item["thumb"]


def faces_linger(app_module):
    return sys.modules["plughub.hub"].FACE_LINGER


def test_room_camera_stranger_only_logged_when_home(app_module, monkeypatch):
    hub, sent, _, _ = _hub(app_module, monkeypatch, role="room")
    monkeypatch.setattr(hub, "face_slot", lambda when=None: "day")
    now = time.time()
    hub._presence = {"dad": {"home": True, "since": now - 3600}, "mom": {"home": False, "since": now - 3600}}
    tick(hub, [face(vec(20))], now)
    tick(hub, [face(vec(20))], now + 1)
    assert sent == [] and hub.face_log.items[-1]["kind"] == "stranger"


def test_enroll_collects_only_single_clear_face(app_module, monkeypatch):
    hub, _, _, _ = _hub(app_module, monkeypatch)
    hub.cameras.state["gate"] = {"person": False}
    now = time.time()
    hub.enroll_start("mom", "媽媽", "family", "gate")
    tick(hub, [face(vec(3)), face(vec(4))], now)  # 兩張臉：不收
    assert hub.enroll_status()["count"] == 0
    for i in range(4):
        tick(hub, [face(vec(3, 0.2, i))], now + i)
    hub.enroll["until"] = 0
    tick(hub, [], now + 10)
    assert hub.enroll is None and hub.enroll_result["ok"] and len(hub.gallery.people["mom"]["feats"]) >= 3


def test_faces_api_requires_camera_permission(app_module, monkeypatch):
    from fastapi.testclient import TestClient

    c = TestClient(app_module.app, base_url="http://hub:8100")
    token, dev = app_module.auth.pair(app_module.auth.new_code())
    c.cookies.set("plughub_token", token)
    assert c.get("/api/faces").status_code == 403
    app_module.hub.cameras.viewers = [dev["id"]]
    app_module.hub.cameras.list = [{"id": "gate", "name": "大門口", "host": "x", "enabled": True}]
    app_module.store.data["people"] = [{"id": "dad", "name": "爸爸", "macs": []}]
    r = c.get("/api/faces").json()
    assert r["family"][0] == {"id": "dad", "name": "爸爸", "kind": "family", "samples": 0, "at": None}
    r = c.post("/api/faces/enroll", json={"camera": "gate", "name": "清潔阿姨"}).json()
    assert r["enroll"]["name"] == "清潔阿姨" and r["enroll"]["pid"].startswith("g-")
    assert c.delete("/api/faces/enroll").json()["enroll"] is None
    monkeypatch.setattr(app_module.store, "scene", lambda sid: {"id": sid} if sid == "s1" else None)
    r = c.put("/api/faces/actions", json={"dad": {"night": "s1", "notify": True}, "ghost": {"notify": True}}).json()
    assert r["actions"] == {"dad": {"notify": True}}
    assert c.get("/api/faces/log/abc.jpg").status_code == 404


def test_pick_who_on_log(app_module, monkeypatch):
    """紀錄上選「這是誰」：改名字、學起來、相似的給建議；選錯可以改，學錯的會拿掉；特徵不外流。"""
    from fastapi.testclient import TestClient

    hub = app_module.hub
    c = TestClient(app_module.app, base_url="http://hub:8100")
    token, dev = app_module.auth.pair(app_module.auth.new_code())
    c.cookies.set("plughub_token", token)
    app_module.store.data["people"] = [{"id": "dad", "name": "爸爸", "macs": []}, {"id": "mom", "name": "媽媽", "macs": []}]
    hub.gallery.people.clear()
    hub.face_log.items.clear()
    f = lambda i, n=0.0, s=0: [round(float(x), 5) for x in vec(i, n, s)]  # noqa: E731
    a = hub.face_log.add({"camera": "客廳", "kind": "stranger", "sim": None, "_feat": f(0)}, b"x")
    b = hub.face_log.add({"camera": "客廳", "kind": "stranger", "sim": None, "_feat": f(0, 0.05, 3)}, b"x")
    z = hub.face_log.add({"camera": "客廳", "kind": "stranger", "sim": None, "_feat": f(9)}, b"x")
    blur = hub.face_log.add({"camera": "客廳", "kind": "stranger", "sim": None, "_feat": []}, b"x")
    fam = hub.face_log.add({"camera": "客廳", "kind": "family", "name": "媽媽", "sim": 0.6})
    url = lambda x: f"/api/faces/log/{x['id']}/who"  # noqa: E731
    app_module.hub.cameras.viewers = []
    assert c.put(url(a), json={"person": "dad"}).status_code == 403
    app_module.hub.cameras.viewers = [dev["id"]]
    r = c.put(url(a), json={"person": "dad"}).json()
    log = {x["id"]: x for x in r["log"]}
    assert r["learned"] and "_feat" not in str(r)
    assert log[a["id"]]["kind"] == "family" and log[a["id"]]["name"] == "爸爸" and log[a["id"]]["picked"] == "dad"
    assert log[b["id"]]["guess"] == {"id": "dad", "name": "爸爸"} and log[b["id"]]["kind"] == "stranger"  # 只是建議
    assert "guess" not in log[z["id"]]
    # 選錯：改成媽媽，爸爸學到的要拿掉
    r = c.put(url(a), json={"person": "mom"}).json()
    assert "dad" not in hub.gallery.people and len(hub.gallery.people["mom"]["feats"]) == 1
    # 新的人：先不要每次來都通知；同名不能重複；照片不清楚不能新增
    r = c.put(url(z), json={"name": "阿嬤"}).json()
    g = next(x for x in r["guests"] if x["name"] == "阿嬤")
    assert g["notify"] is False and g["samples"] == 1
    assert c.put(url(b), json={"name": "阿嬤"}).status_code == 400
    assert c.put(url(blur), json={"name": "某人"}).status_code == 400
    r = c.put(url(blur), json={"person": "dad"}).json()  # 看不清楚：只改名字
    assert r["learned"] is False and "dad" not in hub.gallery.people
    # 改回不認得：阿嬤一張都沒有了就移除
    r = c.put(url(z), json={"person": None}).json()
    assert not r["guests"] and next(x for x in r["log"] if x["id"] == z["id"])["kind"] == "stranger"
    assert c.put(url(fam), json={"person": "dad"}).status_code == 404  # 自動認出來的不能改
    assert c.put(url(a), json={"person": "ghost"}).status_code == 404
    hub.gallery.people.clear()
    hub.face_log.items.clear()


def test_backfill_old_thumbs(app_module, monkeypatch):
    hub = app_module.hub
    hub.face_log.items.clear()
    x = hub.face_log.add({"camera": "客廳", "kind": "stranger", "sim": None}, b"jpeg")
    calls = []
    monkeypatch.setattr(hub.face_engine, "from_thumb", lambda t: calls.append(t) or [0.1])
    app_module._faces_backfill()
    app_module._faces_backfill()
    assert x["_feat"] == [0.1] and calls == [b"jpeg"]
    hub.face_log.items.clear()
