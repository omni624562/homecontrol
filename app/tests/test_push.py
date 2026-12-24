"""網頁推播：加密（RFC 8291）解得開、簽名（VAPID）驗得過；驗證碼只推回同一台，對了才能新增通行金鑰。"""

import base64
import json
import os
import struct

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient

from plughub import push as pushmod

OUT = ("203.0.113.9", 5555)
HOME = ("10.0.2.50", 5555)
BASE = "https://home.example.org:9443"


class Browser:
    """假的瀏覽器：有訂閱的私鑰，解得開推播。"""

    def __init__(self, endpoint="https://fcm.googleapis.com/fcm/send/abc123"):
        self.priv = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.pub = self.priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.sub = {"endpoint": endpoint, "keys": {"p256dh": pushmod.b64(self.pub), "auth": pushmod.b64(self.auth)}}

    def decrypt(self, body: bytes) -> dict:
        salt, (rs, n) = body[:16], struct.unpack(">IB", body[16:21])
        assert rs == 4096 and n == 65
        their = body[21:86]
        shared = self.priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), their))
        hk = lambda s, ikm, info, ln: HKDF(algorithm=hashes.SHA256(), length=ln, salt=s, info=info).derive(ikm)  # noqa: E731
        ikm = hk(self.auth, shared, b"WebPush: info\x00" + self.pub + their, 32)
        plain = AESGCM(hk(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(hk(salt, ikm, b"Content-Encoding: nonce\x00", 12), body[86:], None)
        assert plain.endswith(b"\x02")
        return json.loads(plain[:-1])


def test_encrypt_roundtrip_and_vapid(data_dir):
    p = pushmod.Push(data_dir, clock=lambda: 1_000_000.0)
    b = Browser()
    req = p.request(b.sub, {"title": "家庭中控驗證碼", "body": "1234 5678"})
    assert b.decrypt(req.data) == {"title": "家庭中控驗證碼", "body": "1234 5678"}
    assert "1234" not in req.data.decode("latin1")  # 推播伺服器看不到內容
    assert req.get_header("Content-encoding") == "aes128gcm" and req.get_header("Ttl") == "600"
    # 另一個瀏覽器解不開
    with pytest.raises(Exception):
        Browser().decrypt(req.data)
    # VAPID：用公鑰驗得過，對象是那台推播伺服器
    scheme, rest = req.get_header("Authorization").split(" ", 1)
    t, k = (x.split("=", 1)[1] for x in rest.split(", "))
    head, claims, sig = t.split(".")
    assert scheme == "vapid" and k == p.public_key()
    c = json.loads(pushmod.unb64(claims))
    assert c["aud"] == "https://fcm.googleapis.com" and c["exp"] == 1_000_000 + 43200 and c["sub"].startswith("mailto:")
    raw = pushmod.unb64(sig)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pushmod.unb64(k))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    # 金鑰存起來，重開還是同一把；檔案只有自己讀得到
    assert pushmod.Push(data_dir).public_key() == p.public_key()
    assert (data_dir / "push.json").stat().st_mode & 0o077 == 0


def test_only_known_push_servers():
    b = Browser()
    assert pushmod.clean(b.sub)["endpoint"] == b.sub["endpoint"]
    assert pushmod.clean(Browser("https://web.push.apple.com/abc").sub)
    for bad in ("https://evil.example/x", "http://fcm.googleapis.com/x", "https://fcm.googleapis.com.evil.example/x", "https://127.0.0.1:8100/api/off"):
        with pytest.raises(pushmod.PushError):
            pushmod.clean({**b.sub, "endpoint": bad})
    with pytest.raises(pushmod.PushError):
        pushmod.clean({"endpoint": b.sub["endpoint"], "keys": {"p256dh": "AAAA", "auth": b.sub["keys"]["auth"]}})
    with pytest.raises(pushmod.PushError):
        pushmod.clean(None)


# ---- API ----


@pytest.fixture
def mod(app_module, monkeypatch):
    real = app_module.remotemod.is_outside
    monkeypatch.setattr(app_module.remotemod, "is_outside", lambda h, *a: h == OUT[0] or real(h, lambda: set()))
    monkeypatch.setattr(app_module.remote, "sync_host", lambda: "home.example.org")
    monkeypatch.setattr(app_module.hub.notifier, "send", lambda *a, **k: None)
    pushed = []
    monkeypatch.setattr(app_module.push, "send", lambda sub, payload, ttl=600: pushed.append((sub["endpoint"], payload)))
    app_module.pushed = pushed
    return app_module


def mk(mod, addr):
    async def app(scope, receive, send):
        await mod.app({**scope, "client": addr}, receive, send)
    return TestClient(app, base_url=BASE)


def phone(mod):
    token, dev = mod.auth.pair(mod.auth.new_code(), "Pixel 手機")
    mod.auth.set_remote(dev["id"], True)
    home, out = mk(mod, HOME), mk(mod, OUT)
    home.cookies.set("plughub_token", token)
    out.cookies.set("plughub_token", token)
    return home, out, dev


def test_api_subscribe_only_when_trusted(mod):
    home, out, dev = phone(mod)
    b = Browser()
    got = home.get("/api/push").json()
    assert (got["key"], got["can"], got["on"], got["cats"]) == (mod.push.public_key(), True, False, [])
    # 在外面、還沒按指紋：不能綁推播（不然偷通行證的人可以綁自己的）
    assert out.post("/api/push", json={"subscription": b.sub}).status_code == 401
    assert home.post("/api/push", json={"subscription": {**b.sub, "endpoint": "https://evil.example/x"}}).status_code == 400
    r = home.post("/api/push", json={"subscription": b.sub})
    assert r.status_code == 200 and r.json()["on"] is True
    assert mod.pushed[-1][0] == b.sub["endpoint"] and mod.pushed[-1][1]["title"] == "推播設定好了"
    assert dev["push"]["endpoint"] == b.sub["endpoint"]
    assert next(d for d in home.get("/api/auth/devices").json()["devices"] if d["id"] == dev["id"])["push"] is True
    assert home.delete("/api/push").json()["on"] is False and "push" not in dev
    # Wi-Fi 自動認得的（沒有自己的通行證）不能綁
    mod._is_local = lambda request: True
    assert mk(mod, HOME).post("/api/push", json={"subscription": b.sub}).status_code == 409


def test_api_push_code_lets_same_device_enroll(mod):
    home, out, dev = phone(mod)
    assert out.post("/api/passkeys/push-code").status_code == 409  # 沒綁推播
    assert out.get("/api/auth").json()["push"] is False
    home.post("/api/push", json={"subscription": Browser().sub})
    st = out.get("/api/auth").json()
    assert st["passkey"] is True and st["push"] is True and st["enroll"] is False

    assert out.post("/api/passkeys/push-code").json()["ok"]
    endpoint, payload = mod.pushed[-1]
    assert endpoint == dev["push"]["endpoint"]  # 只推回這台
    code = payload["url"].split("pkcode=")[1]
    assert len(code) == 8 and code[:4] in payload["body"]
    assert out.post("/api/passkeys/push-code").status_code == 429  # 1 分鐘內不重送
    assert out.post("/api/passkeys/push-code/verify", json={"code": "0" * 8 if code != "0" * 8 else "1" * 8}).status_code == 403
    assert out.get("/api/auth").json()["enroll"] is False
    assert out.post("/api/passkeys/push-code/verify", json={"code": f"{code[:4]} {code[4:]}"}).json()["ok"]
    assert out.get("/api/auth").json()["enroll"] is True
    assert out.post("/api/passkeys/push-code/verify", json={"code": code}).status_code == 403  # 用一次就失效
    assert out.post("/api/passkeys/register/options").status_code == 200  # 可以新增了
    assert out.get("/api/auth/devices").status_code == 401  # 其他還是不行


def test_api_push_code_wrong_too_many_and_stranger(mod):
    home, out, dev = phone(mod)
    home.post("/api/push", json={"subscription": Browser().sub})
    out.post("/api/passkeys/push-code")
    code = mod.pushed[-1][1]["url"].split("pkcode=")[1]
    bad = "0" * 8 if code != "0" * 8 else "1" * 8
    for _ in range(4):
        assert out.post("/api/passkeys/push-code/verify", json={"code": bad}).json()["detail"] == "驗證碼不對"
    assert "作廢" in out.post("/api/passkeys/push-code/verify", json={"code": bad}).json()["detail"]
    assert out.post("/api/passkeys/push-code/verify", json={"code": code}).status_code == 403  # 對的也沒用了
    # 沒有通行證的人、沒核准在外面用的裝置：連要都不能要
    assert mk(mod, OUT).post("/api/passkeys/push-code").status_code == 401
    mod.auth.set_remote(dev["id"], False)
    assert out.post("/api/passkeys/push-code").status_code == 401


def test_api_dead_subscription_is_dropped(mod, monkeypatch):
    home, out, dev = phone(mod)
    home.post("/api/push", json={"subscription": Browser().sub})

    def gone(sub, payload, ttl=600):
        raise mod.pushmod.Gone("這台的推播訂閱失效了，要重新打開")  # 要用 app 那一份模組的類別（測試會重新載入）
    monkeypatch.setattr(mod.push, "send", gone)
    assert out.post("/api/passkeys/push-code").status_code == 410
    assert "push" not in dev


# ---- 通知推播：每台裝置自己選類別 ----


def inline(mod, monkeypatch):
    """推播本來是開執行緒送的：測試裡改成當場送（只換 main 裡用的那一個，不動測試工具自己的執行緒）。"""
    class Now:
        def __init__(self, target, args=(), daemon=None):
            self.go = lambda: target(*args)

        def start(self):
            self.go()

    class Shim:
        Thread = Now

    monkeypatch.setattr(mod, "threading", Shim)
    # 這份測試的 fixture 把 notifier.send 換成空的（免得真的發 LINE）：這裡要走真的那一個，才會經過推播
    n = mod.hub.notifier
    monkeypatch.setattr(n, "send", lambda *a, **k: type(n).send(n, *a, **k))


def test_push_cat_rules(mod):
    assert mod.push_cat("⚠️ 可能有人跌倒", "urgent", "urgent") == "urgent"
    assert mod.push_cat("🔥 客廳：煙霧警報", "normal", "door") == "urgent"  # 警示符號一律算緊急
    assert mod.push_cat("插座功率過高", "urgent", None) == "urgent"
    assert mod.push_cat("大門口：同一個不認得的人今天第 2 次出現", "default", "door") == "door"
    assert mod.push_cat("May回到家了", "default", "family") == "family"
    assert mod.push_cat("這週的家", "default", None) == "other"  # 原本只送 LINE 的：其他通知
    assert mod.push_cat("電器開很久了", "default", "nope") == "other"


def test_notify_reaches_only_devices_that_chose_the_category(mod, monkeypatch):
    inline(mod, monkeypatch)
    home, out, dev = phone(mod)
    _t, other = mod.auth.pair(mod.auth.new_code(), "客人的手機")
    b1, b2 = Browser("https://fcm.googleapis.com/fcm/send/one"), Browser("https://fcm.googleapis.com/fcm/send/two")
    home.post("/api/push", json={"subscription": b1.sub})
    other["push"] = b2.sub
    mod.hub.cameras.viewers = [dev["id"]]
    info = home.get("/api/push").json()
    assert info["cats"] == [] and [c["id"] for c in info["all"]] == ["urgent", "door", "family", "other", "sec"] and not any(c["locked"] for c in info["all"])
    assert home.put("/api/push", json={"cats": ["door", "urgent", "nope"]}).json()["cats"] == ["urgent", "door"]
    other["push_cats"] = ["urgent", "door"]  # 客人的手機沒有看攝影機的權限

    mod.pushed.clear()
    n = mod.hub.notifier
    n.mark("door", mod.hub.clip_link("g", 1795488000.9))
    n.send("大門口有不認得的人", "14:32 看到看得清楚、但不認得的臉")
    assert [e for e, _ in mod.pushed] == [b1.sub["endpoint"]]  # 沒權限的那台收不到門口的通知
    payload = mod.pushed[0][1]
    assert payload["url"] == "/#cameras/clip/g/1795488000" and payload["actions"] == [{"action": "open", "title": "看錄影"}]
    assert payload["title"] == "大門口有不認得的人" and "image" not in payload  # 只有文字，不放畫面

    mod.pushed.clear()
    n.send("⚠️ 高風險電器關不掉！", "電暖器 沒有回應", "urgent")  # 緊急：兩台都收
    assert sorted(e for e, _ in mod.pushed) == sorted([b1.sub["endpoint"], b2.sub["endpoint"]])

    mod.pushed.clear()
    n.mark("family", "/#cameras")
    n.send("May回到家了", "門口攝影機 18:02 認出 May")  # 沒人選「家人動態」
    n.send("這週的家", "…")  # 沒分類的算「其他通知」，沒人選；而且上一則的分類不會留到這一則
    assert mod.pushed == []

    # 「誰收得到」的清單
    rows = {d["name"]: d for d in home.get("/api/push/devices").json()["devices"]}
    assert rows["Pixel 手機"]["on"] and rows["Pixel 手機"]["cats"] == ["緊急", "門口和攝影機"] and rows["Pixel 手機"]["current"]
    assert rows["客人的手機"]["cats"] == ["緊急", "門口和攝影機"]
    # 測試通知；沒開推播的不能設
    assert home.post("/api/push/test").json()["ok"] and mod.pushed[-1][1]["title"] == "測試通知"
    home.delete("/api/push")
    assert home.put("/api/push", json={"cats": ["urgent"]}).status_code == 409


def test_door_category_needs_camera_permission(mod):
    home, _out, dev = phone(mod)
    home.post("/api/push", json={"subscription": Browser().sub})
    mod.hub.cameras.viewers = ["someone-else"]
    assert next(c for c in home.get("/api/push").json()["all"] if c["id"] == "door")["locked"] is True
    assert home.put("/api/push", json={"cats": ["door"]}).status_code == 403
    assert home.put("/api/push", json={"cats": ["urgent", "family"]}).json()["cats"] == ["urgent", "family"]


def test_dead_subscription_is_dropped_on_notify(mod, monkeypatch):
    inline(mod, monkeypatch)
    home, _out, dev = phone(mod)
    home.post("/api/push", json={"subscription": Browser().sub})
    home.put("/api/push", json={"cats": ["urgent"]})

    def gone(sub, payload, ttl=600):
        raise mod.pushmod.Gone("失效")
    monkeypatch.setattr(mod.push, "send", gone)
    mod.hub.notifier.send("⚠️ 測試", "x", "urgent")
    assert "push" not in dev


def test_mobile_first_flag(mod):
    """推播以行動裝置為主：記下每台是手機還是電腦（瀏覽器說的優先，沒說看 User-Agent）。"""
    home, _out, dev = phone(mod)
    assert mod._is_mobile("Mozilla/5.0 (Linux; Android 16; Pixel 11) Chrome/140 Mobile Safari/537.36")
    assert mod._is_mobile("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)") and not mod._is_mobile("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140")
    # 沒說：看 User-Agent
    pc = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140 Safari/537.36"}
    assert home.get("/api/push", headers=pc).json()["mobile"] is False and dev["mobile"] is False
    # 瀏覽器自己說是行動裝置（例如 iPad 的 User-Agent 會假裝成 Mac）：以它為準
    r = home.post("/api/push", json={"subscription": Browser().sub, "mobile": True}, headers=pc)
    assert r.json()["mobile"] is True and dev["mobile"] is True
    assert home.get("/api/push", headers=pc).json()["mobile"] is True  # 之後不會被 User-Agent 改回去
    # 清單：開著的、行動裝置排前面，並標出種類
    _t, laptop = mod.auth.pair(mod.auth.new_code(), "筆電")
    laptop.update(push=Browser("https://fcm.googleapis.com/fcm/send/pc").sub, mobile=False)
    _t, idle = mod.auth.pair(mod.auth.new_code(), "沒開的")
    rows = home.get("/api/push/devices").json()["devices"]
    assert [(d["name"], d["on"], d["mobile"]) for d in rows] == [("Pixel 手機", True, True), ("筆電", True, False), ("沒開的", False, None)]


def test_settings_switch_which_devices_get_push(mod, monkeypatch):
    """設定頁勾哪些裝置收推播：勾掉的不送（訂閱留著）；勾回來、從沒選過類別的全部都收；沒訂閱過的不能勾。"""
    inline(mod, monkeypatch)
    home, _out, dev = phone(mod)
    _t, other = mod.auth.pair(mod.auth.new_code(), "May 的手機")
    _t, none = mod.auth.pair(mod.auth.new_code(), "阿爸的手機")
    b1, b2 = Browser("https://fcm.googleapis.com/fcm/send/one"), Browser("https://fcm.googleapis.com/fcm/send/two")
    home.post("/api/push", json={"subscription": b1.sub})
    home.put("/api/push", json={"cats": ["urgent"]})
    other["push"] = b2.sub  # 訂閱過、還沒選類別

    rows = {d["name"]: d for d in home.get("/api/push/devices").json()["devices"]}
    assert rows["May 的手機"]["sub"] and rows["May 的手機"]["on"] and not rows["阿爸的手機"]["sub"]
    assert home.patch(f"/api/devices/{none['id']}", json={"push": True}).status_code == 409  # 要在那台自己打開

    assert home.patch(f"/api/devices/{dev['id']}", json={"push": False}).status_code == 200
    assert dev["push_off"] and dev["push"]  # 訂閱留著
    assert home.get("/api/push").json()["on"] is False  # 那台自己看也是關著
    assert home.patch(f"/api/devices/{other['id']}", json={"push": True}).status_code == 200
    assert other["push_cats"] == ["urgent", "family", "other"]  # 全部都收（不能看攝影機的不收門口）

    mod.pushed.clear()
    mod.hub.notifier.send("⚠️ 高風險電器關不掉！", "電暖器 沒有回應", "urgent")
    assert [e for e, _ in mod.pushed] == [b2.sub["endpoint"]]  # 勾掉的 Pixel 沒收到
    rows = {d["name"]: d for d in home.get("/api/push/devices").json()["devices"]}
    assert rows["Pixel 手機"]["sub"] and not rows["Pixel 手機"]["on"]

    # 那台自己再按一次「打開推播」：設定頁的勾也回來
    home.post("/api/push", json={"subscription": b1.sub})
    assert "push_off" not in dev and home.get("/api/push").json()["on"] is True


def test_line_switch_off_means_push_only(mod, monkeypatch):
    """「用 LINE 送」關掉：權杖留著，通知只走推播。"""
    inline(mod, monkeypatch)
    n = mod.hub.notifier
    lined = []
    monkeypatch.setattr(n, "_token", lambda: "t")
    monkeypatch.setattr(n, "_push", lambda *a: lined.append(a[0]))
    home, _out, _dev = phone(mod)
    n.send_sync("天氣", "下雨")
    assert lined == ["天氣"]
    assert home.put("/api/notify", json={"line_on": False}).json()["line_on"] is False
    n.send_sync("天氣", "晴")
    assert lined == ["天氣"] and mod.store.data["settings"]["notify"]["line"] is False
    assert home.put("/api/notify", json={"line_on": True}).json()["line_on"] is True
