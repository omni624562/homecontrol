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
    monkeypatch.setattr(app_module.push, "send", lambda sub, payload: pushed.append((sub["endpoint"], payload)))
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
    assert home.get("/api/push").json() == {"key": mod.push.public_key(), "can": True, "on": False}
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

    def gone(sub, payload):
        raise mod.pushmod.Gone("這台的推播訂閱失效了，要重新打開")  # 要用 app 那一份模組的類別（測試會重新載入）
    monkeypatch.setattr(mod.push, "send", gone)
    assert out.post("/api/passkeys/push-code").status_code == 410
    assert "push" not in dev
