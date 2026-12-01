"""裝置金鑰：外面來的連線要有用那個瀏覽器的私鑰簽出來的短期通行證；通行證被複製到別台也沒用。"""

import base64
import time

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi.testclient import TestClient

from plughub import devkey

OUT = ("203.0.113.9", 5555)
HOME = ("10.0.2.50", 5555)
BASE = "https://home.example.org:9443"


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class BrowserKey:
    """假的瀏覽器：私鑰只在這裡。"""

    def __init__(self):
        self.priv = ec.generate_private_key(ec.SECP256R1())
        self.pub = b64(self.priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def sign(self, nonce: str) -> str:
        r, s = decode_dss_signature(self.priv.sign(devkey._unb64(nonce), ec.ECDSA(hashes.SHA256())))
        return b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def test_prove_and_expire():
    clock = Clock()
    p = devkey.Proofs(clock=clock)
    k = BrowserKey()
    dev = {"id": "d1", "dk": devkey.clean_pub(k.pub)}
    assert dev["dk"] == k.pub and devkey.clean_pub("AAAA") is None and devkey.clean_pub(None) is None
    token = p.prove(dev, k.sign(p.challenge("d1")))
    assert token and p.ok(token, dev) and not p.ok(token, {"id": "d2"}) and not p.ok(None, dev)
    # 別把金鑰簽的、題目重用、題目過期：都不行
    assert p.prove(dev, BrowserKey().sign(p.challenge("d1"))) is None
    nonce = p.challenge("d1")
    assert p.prove(dev, k.sign(nonce)) and p.prove(dev, k.sign(nonce)) is None
    nonce = p.challenge("d1")
    clock.t += devkey.NONCE_TTL + 1
    assert p.prove(dev, k.sign(nonce)) is None
    assert p.prove(dev, "garbage") is None and p.prove({"id": "d1"}, k.sign(p.challenge("d1"))) is None
    # 20 分鐘後過期；換金鑰時之前的作廢
    token = p.prove(dev, k.sign(p.challenge("d1")))
    clock.t += devkey.PROOF_TTL + 1
    assert not p.ok(token, dev)
    token = p.prove(dev, k.sign(p.challenge("d1")))
    p.drop("d1")
    assert not p.ok(token, dev)


# ---- API ----


@pytest.fixture
def mod(app_module, monkeypatch):
    real = app_module.remotemod.is_outside
    monkeypatch.setattr(app_module.remotemod, "is_outside", lambda h, *a: h == OUT[0] or real(h, lambda: set()))
    monkeypatch.setattr(app_module.remote, "sync_host", lambda: "home.example.org")
    monkeypatch.setattr(app_module.hub.notifier, "send", lambda *a, **k: None)
    return app_module


def mk(mod, addr):
    async def app(scope, receive, send):
        await mod.app({**scope, "client": addr}, receive, send)
    return TestClient(app, base_url=BASE)


def verified_phone(mod):
    """配對過、核准在外面用、通行金鑰也驗過的手機。"""
    token, dev = mod.auth.pair(mod.auth.new_code(), "Pixel 手機")
    mod.auth.set_remote(dev["id"], True)
    dev["pk_at"], dev["pk_key"] = time.time(), "k"
    mod.passkeys.keys.append({"id": "k", "pub": "x", "name": "測試", "created": 0})
    home, out = mk(mod, HOME), mk(mod, OUT)
    home.cookies.set("plughub_token", token)
    out.cookies.set("plughub_token", token)
    return home, out, token, dev


def prove(c, k):
    nonce = c.post("/api/auth/proof/challenge").json()["nonce"]
    return c.post("/api/auth/proof", json={"sig": k.sign(nonce)})


def test_api_stolen_cookie_is_useless_outside(mod):
    home, out, token, dev = verified_phone(mod)
    k = BrowserKey()
    assert out.get("/api/auth/devices").status_code == 200  # 還沒登記裝置金鑰：照舊
    assert home.get("/api/auth").json()["dk"] is False
    # 在外面不能自己登記（不然偷通行證的人可以登記自己的）
    assert out.post("/api/auth/key", json={"pub": k.pub}).status_code == 403
    assert home.post("/api/auth/key", json={"pub": "AAAA"}).status_code == 400
    r = home.post("/api/auth/key", json={"pub": k.pub})
    assert r.status_code == 200 and "plughub_proof" in r.cookies and home.get("/api/auth").json()["dk"] is True
    assert "dk" not in str(mod.auth.public())  # 公鑰不用回給畫面

    # 現在在外面：只有通行證不夠
    r = out.get("/api/auth/devices")
    assert r.status_code == 401 and r.json()["proof"] is True
    st = out.get("/api/auth").json()
    assert st["paired"] is False and st["proof"] is True and st["passkey"] is True
    # 原本的瀏覽器：簽名換短期通行證，就能用
    r = prove(out, k)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "secure" in r.headers["set-cookie"].lower()
    assert out.get("/api/auth/devices").status_code == 200 and out.get("/api/auth").json()["paired"] is True
    # 在家不檢查
    home.cookies.delete("plughub_proof")
    assert home.get("/api/auth/devices").status_code == 200

    # 小偷：通行證複製走了，但沒有私鑰
    thief = mk(mod, OUT)
    thief.cookies.set("plughub_token", token)
    assert thief.get("/api/auth/devices").status_code == 401
    assert prove(thief, BrowserKey()).status_code == 403
    assert thief.post("/api/passkeys/register/options").status_code == 401  # 不能自己加通行金鑰
    assert thief.put("/api/passkeys", json={"hours": 720}).status_code == 401
    assert thief.post("/api/auth/key", json={"pub": BrowserKey().pub}).status_code == 401  # 連門都進不了
    # 小偷連短期通行證都複製走：能用到它過期為止（20 分鐘），之後換不到新的
    thief.cookies.set("plughub_proof", out.cookies.get("plughub_proof"))
    assert thief.get("/api/auth/devices").status_code == 200
    mod.proofs.clock = lambda: time.time() + devkey.PROOF_TTL + 1
    assert thief.get("/api/auth/devices").status_code == 401 and prove(thief, BrowserKey()).status_code == 403
    assert prove(out, k).status_code == 200 and out.get("/api/auth/devices").status_code == 200  # 本人重簽就好


def test_api_lost_key_rebinds_with_passkey(mod):
    """清了瀏覽器資料、金鑰不見：在外面用通行金鑰按一次指紋，換一把新的。"""
    from test_passkey import SoftKey, b64 as pb64

    token, dev = mod.auth.pair(mod.auth.new_code(), "Pixel 手機")
    mod.auth.set_remote(dev["id"], True)
    home, out = mk(mod, HOME), mk(mod, OUT)
    home.cookies.set("plughub_token", token)
    out.cookies.set("plughub_token", token)
    old, new, pk = BrowserKey(), BrowserKey(), SoftKey()
    opts = home.post("/api/passkeys/register/options").json()
    r = home.post("/api/passkeys/register", json={"credential": pk.create(opts), "pub": old.pub})
    assert r.status_code == 200 and r.json()["keys"] and "plughub_proof" in r.cookies and dev["dk"] == old.pub

    assert out.get("/api/auth/devices").status_code == 401  # 外面沒有短期通行證
    assert prove(out, new).status_code == 403  # 新的金鑰伺服器不認
    # 只送新公鑰、不按指紋：不行（/api/passkeys/auth 要有通行金鑰的簽名）
    assert out.post("/api/passkeys/auth", json={"credential": {}, "pub": new.pub}).status_code in (400, 403)
    assert dev["dk"] == old.pub
    opts = out.post("/api/passkeys/auth/options").json()
    r = out.post("/api/passkeys/auth", json={"credential": pk.get(opts), "pub": new.pub})
    assert r.status_code == 200 and dev["dk"] == new.pub and pb64(pk.id) == dev["pk_key"]
    assert out.get("/api/auth/devices").status_code == 200  # 同一個回應裡就拿到新的兩張通行證
    assert prove(out, old).status_code == 403 and prove(out, new).status_code == 200
