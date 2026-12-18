"""通行金鑰：從外面連要按指紋。用一把軟體做的假金鑰（P-256）跑完整的登記、驗證。"""

import base64
import hashlib
import json
import os

import pytest
from fastapi.testclient import TestClient

cbor2 = pytest.importorskip("cbor2")
pytest.importorskip("webauthn")

from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from plughub.passkey import PasskeyError, Passkeys  # noqa: E402

RP = "home.example.org"
ORIGIN = f"https://{RP}:9443"
OUT = ("203.0.113.9", 5555)
HOME = ("10.0.2.50", 5555)


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class SoftKey:
    """假的手機：私鑰在這裡，按指紋 = uv=True。"""

    def __init__(self) -> None:
        self.priv = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(32)
        self.count = 0

    def _auth_data(self, rp: str, attested: bool, uv: bool) -> bytes:
        self.count += 1
        flags = 0x01 | (0x04 if uv else 0) | (0x40 if attested else 0)
        out = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")
        if attested:
            n = self.priv.public_key().public_numbers()
            cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
            out += bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return out

    def _client(self, kind: str, options: dict, origin: str) -> bytes:
        return json.dumps({"type": kind, "challenge": options["challenge"], "origin": origin, "crossOrigin": False}).encode()

    def create(self, options: dict, origin: str = ORIGIN, rp: str = RP) -> dict:
        cd = self._client("webauthn.create", options, origin)
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": self._auth_data(rp, True, True)})
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(cd), "attestationObject": b64(att)}}

    def get(self, options: dict, origin: str = ORIGIN, rp: str = RP, uv: bool = True) -> dict:
        cd = self._client("webauthn.get", options, origin)
        ad = self._auth_data(rp, False, uv)
        sig = self.priv.sign(ad + hashlib.sha256(cd).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(cd), "authenticatorData": b64(ad), "signature": b64(sig)}}


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def enrolled(data_dir, clock=None):
    p = Passkeys(data_dir, clock=clock or Clock())
    k = SoftKey()
    p.register("d1", RP, ORIGIN, k.create(p.register_options("d1", RP)), "Pixel 手機")
    return p, k


def test_register_and_verify(data_dir):
    p, k = enrolled(data_dir)
    assert [x["name"] for x in p.public()["keys"]] == ["Pixel 手機"]
    text = (data_dir / "passkeys.json").read_text("utf-8")
    assert "pub" in text  # 只有公鑰
    got = p.verify("d1", RP, ORIGIN, k.get(p.auth_options("d1", RP)))
    assert got["name"] == "Pixel 手機" and got["last_used"]
    assert Passkeys(data_dir).keys[0]["id"] == b64(k.id)  # 重開還在
    # 同一把不能登記兩次（瀏覽器會先擋，伺服器也擋）
    with pytest.raises(PasskeyError):
        p.register("d1", RP, ORIGIN, k.create(p.register_options("d1", RP)))


def test_verify_rejects_bad_things(data_dir):
    p, k = enrolled(data_dir)
    opts = p.auth_options("d1", RP)
    with pytest.raises(PasskeyError):  # 別的網站騙來的簽名
        p.verify("d1", RP, ORIGIN, k.get(opts, origin="https://evil.example"))
    with pytest.raises(PasskeyError):  # 挑戰用過就沒了（上面那次已經用掉）
        p.verify("d1", RP, ORIGIN, k.get(opts))
    with pytest.raises(PasskeyError):  # 沒按指紋
        p.verify("d1", RP, ORIGIN, k.get(p.auth_options("d1", RP), uv=False))
    with pytest.raises(PasskeyError):  # 沒登記過的金鑰
        p.verify("d1", RP, ORIGIN, SoftKey().get(p.auth_options("d1", RP)))
    with pytest.raises(PasskeyError):  # 別台裝置要的挑戰不能拿來用
        opts = p.auth_options("d2", RP)
        p.verify("d1", RP, ORIGIN, k.get(opts))
    other = SoftKey()  # 簽名的私鑰不對
    other.id = k.id
    with pytest.raises(PasskeyError):
        p.verify("d1", RP, ORIGIN, other.get(p.auth_options("d1", RP)))
    assert p.verify("d1", RP, ORIGIN, k.get(p.auth_options("d1", RP)))


def test_challenge_expires(data_dir):
    clock = Clock()
    p, k = enrolled(data_dir, clock)
    opts = p.auth_options("d1", RP)
    clock.t += 301
    with pytest.raises(PasskeyError):
        p.verify("d1", RP, ORIGIN, k.get(opts))


def test_hours_and_remove(data_dir):
    p, k = enrolled(data_dir)
    with pytest.raises(PasskeyError):
        p.set(5)
    p.set(1440)
    assert Passkeys(data_dir).minutes == 1440
    p.set(10)
    dev = {"pk_at": p.clock() - 9 * 60}
    assert p.left(dev) == 60
    dev["pk_at"] -= 61
    assert p.left(dev) == 0 and not p.fresh(dev)
    p.path.write_text('{"hours": 24, "keys": []}', "utf-8")  # 舊檔記的是小時
    assert Passkeys(data_dir).minutes == 1440
    p.set(1440)
    assert p.required()
    assert p.remove(b64(k.id)) and p.required()  # 沒有金鑰也一樣要驗：外面就是進不來
    assert not p.remove("nope")


def test_fresh_window(data_dir):
    clock = Clock()
    p, _k = enrolled(data_dir, clock)
    dev = {"id": "d1"}
    p.set(60)
    assert not p.fresh(dev) and p.left(dev) == 0  # 一律要驗，沒有開關
    dev["pk_at"] = clock.t
    assert p.fresh(dev) and p.left(dev) == 3600
    clock.t += 3601
    assert not p.fresh(dev)
    # 閒置才到期：有在操作就往後延；過期之後再操作不會救回來
    dev["pk_at"] = clock.t
    clock.t += 10
    assert not p.touch(dev)  # 太密不記
    clock.t += 3000
    assert p.touch(dev) and p.left(dev) == 3600
    clock.t += 3000
    assert p.fresh(dev)
    clock.t += 601
    assert not p.fresh(dev) and not p.touch(dev) and not p.fresh(dev)


# ---- API ----


@pytest.fixture
def mod(app_module, monkeypatch):
    real = app_module.remotemod.is_outside
    monkeypatch.setattr(app_module.remotemod, "is_outside", lambda h, *a: h == OUT[0] or real(h, lambda: set()))
    monkeypatch.setattr(app_module.remote, "sync_host", lambda: RP)
    sent = []
    monkeypatch.setattr(app_module.hub.notifier, "send", lambda title, text, *a, **k: sent.append(title))
    app_module.sent = sent
    return app_module


def mk(mod, addr, base=ORIGIN):
    async def app(scope, receive, send):
        await mod.app({**scope, "client": addr}, receive, send)
    return TestClient(app, base_url=base)


def paired(mod, addr, base=ORIGIN):
    token, dev = mod.auth.pair(mod.auth.new_code(), "Pixel 手機")
    mod.auth.set_remote(dev["id"], True)
    c = mk(mod, addr, base)
    c.cookies.set("plughub_token", token)
    return c, token, dev


def enroll(c) -> SoftKey:
    k = SoftKey()
    opts = c.post("/api/passkeys/register/options").json()
    assert opts["rp"]["id"] == RP and opts["authenticatorSelection"]["userVerification"] == "required"
    r = c.post("/api/passkeys/register", json={"credential": k.create(opts)})
    assert r.status_code == 200, r.text
    return k


def test_api_needs_the_domain(mod):
    c, _t, _d = paired(mod, HOME, "https://10.0.2.5:8443")
    r = c.get("/api/passkeys").json()
    assert r["here"] is False and r["host"] == RP and "on" not in r and r["supported"]
    r = c.post("/api/passkeys/register/options")
    assert r.status_code == 409 and RP in r.json()["detail"]
    assert c.put("/api/passkeys", json={"minutes": 5}).status_code == 400


def test_api_outside_flow(mod):
    home, token, dev = paired(mod, HOME)
    k = enroll(home)
    assert "登記了新的通行金鑰" in mod.sent
    r = home.get("/api/passkeys").json()
    assert r["here"] and [x["name"] for x in r["keys"]] == ["Pixel 手機"]
    assert "pub" not in json.dumps(r)

    out = mk(mod, OUT)
    out.cookies.set("plughub_token", token)
    assert home.put("/api/passkeys", json={"minutes": 1440}).json()["minutes"] == 1440
    assert out.get("/api/auth/devices").status_code == 200  # 登記時按過指紋，算驗過
    dev.pop("pk_at")  # 假裝過期了

    # 外面有通行證也不夠，一律要按指紋
    r = out.get("/api/auth/devices")
    assert r.status_code == 401 and r.json()["passkey"] is True
    assert out.get("/api/auth").json()["passkey"] is True and out.get("/api/auth").json()["paired"] is False
    assert home.get("/api/auth/devices").status_code == 200  # 在家不受影響
    assert out.put("/api/passkeys", json={"minutes": 43200}).status_code == 401  # 沒驗過不能改設定
    assert out.post("/api/passkeys/register/options").status_code == 401  # 也不能自己登記一把

    # 按錯（別的金鑰）不行
    opts = out.post("/api/passkeys/auth/options").json()
    assert out.post("/api/passkeys/auth", json={"credential": SoftKey().get(opts)}).status_code == 403
    assert out.get("/api/auth/devices").status_code == 401

    opts = out.post("/api/passkeys/auth/options").json()
    assert [c["id"] for c in opts["allowCredentials"]] == [b64(k.id)]
    r = out.post("/api/passkeys/auth", json={"credential": k.get(opts)})
    assert r.status_code == 200 and r.json()["left"] == 86400
    new = r.cookies.get("plughub_token")
    assert new and new != token and "secure" in r.headers["set-cookie"].lower()
    assert "在外面用通行金鑰登入" in mod.sent

    # 同一台、同一把金鑰之後在外面再按：記在安全紀錄就好，不再每次通知
    opts = out.post("/api/passkeys/auth/options").json()
    assert out.post("/api/passkeys/auth", json={"credential": k.get(opts)}).status_code == 200
    assert mod.sent.count("在外面用通行金鑰登入") == 1

    # 之後這台在外面能用；被偷的舊通行證當場失效
    devices = out.get("/api/auth/devices").json()
    assert devices["passkey"] is True and 86000 < devices["devices"][0]["pk_left"] <= 86400
    assert out.get("/api/auth").json()["paired"] is True
    thief = mk(mod, OUT)
    thief.cookies.set("plughub_token", token)
    assert thief.get("/api/auth/devices").status_code == 401

    # 登出這台：外面要重按指紋，配對和通行金鑰都還在；按完又進得來
    r = out.post("/api/auth/logout").json()
    assert r == {"ok": True, "paired": True, "outside": True}
    assert out.get("/api/auth/devices").status_code == 401
    assert out.get("/api/auth").json().get("passkey") is True
    assert out.post("/api/auth/logout").status_code == 401  # 已經登出的不能再叫
    opts = out.post("/api/passkeys/auth/options").json()
    r = out.post("/api/passkeys/auth", json={"credential": k.get(opts)})
    assert r.status_code == 200
    assert out.get("/api/auth/devices").status_code == 200

    # 閒置才到期：畫面自己在背景更新（GET）不算操作，回報「有人在用」才往後延
    d = next(x for x in mod.auth.devices if x.get("pk_at"))
    d["pk_at"] -= 86400 - 120  # 剩 2 分鐘
    assert out.get("/api/auth/devices").status_code == 200 and "pk_seen" not in d
    assert out.get("/api/auth/active").status_code == 200 and d["pk_seen"] > d["pk_at"] + 86000
    assert out.get("/api/auth").json()["idle_s"] == 86400
    d["pk_seen"] = d["pk_at"] = d["pk_at"] - 200  # 放到過期：再回報也沒用，要重按
    assert out.get("/api/auth/active").status_code == 401
    opts = out.post("/api/passkeys/auth/options").json()
    r = out.post("/api/passkeys/auth", json={"credential": k.get(opts)})
    new = r.cookies.get("plughub_token")
    assert r.status_code == 200 and out.get("/api/auth/devices").status_code == 200

    # 讓所有裝置重新驗證
    assert out.post("/api/passkeys/reverify").json()["ok"]
    assert out.get("/api/auth/devices").status_code == 401

    # 最後一把移除：外面還是要通行金鑰（進不來，要回家再登記）
    assert home.cookies.set("plughub_token", new) is None
    assert home.delete(f"/api/passkeys/{b64(k.id)}").json()["keys"] == []
    assert out.get("/api/auth/devices").status_code == 401
    assert out.post("/api/passkeys/auth/options").status_code == 400


def test_api_outside_without_cookie_gets_nothing(mod):
    home, _t, _d = paired(mod, HOME)
    enroll(home)
    stranger = mk(mod, OUT)
    assert stranger.post("/api/passkeys/auth/options").status_code == 401
    assert stranger.get("/api/passkeys").status_code == 401


def test_api_try_at_home_does_not_change_cookie(mod):
    home, token, dev = paired(mod, HOME)
    k = enroll(home)
    opts = home.post("/api/passkeys/auth/options").json()
    r = home.post("/api/passkeys/auth", json={"credential": k.get(opts)})
    assert r.status_code == 200 and dev.get("pk_at")
    assert "在外面用通行金鑰登入" not in mod.sent


def test_api_no_keys_means_no_way_in_from_outside(mod):
    _home, token, _dev = paired(mod, HOME)
    out = mk(mod, OUT)
    out.cookies.set("plughub_token", token)
    r = out.get("/api/auth/devices")
    assert r.status_code == 401 and r.json()["passkey"] is True


def test_api_handoff_from_vpn_to_domain(mod):
    """在公司連 VPN、用 IP 配對的電腦：帶一次性通行碼到網址那邊，從外面登記第一把通行金鑰。"""
    vpn, _token, src = paired(mod, HOME, "https://10.0.2.5:8443")
    tok = vpn.post("/api/auth/handoff").json()["token"]

    out = mk(mod, OUT)  # 網址那邊：沒有通行證
    assert out.get("/api/auth").json()["paired"] is False
    assert out.post("/api/auth/handoff").status_code == 403  # 外面不能自己要通行碼
    assert out.post("/api/auth/handoff/claim", json={"token": "x" * 43}).status_code == 403
    r = out.post("/api/auth/handoff/claim", json={"token": tok})
    assert r.status_code == 200 and r.json()["device"]["name"] == "Pixel 手機（網址）"
    assert "secure" in r.headers["set-cookie"].lower() and "有裝置改用網址開" in mod.sent
    assert mk(mod, OUT).post("/api/auth/handoff/claim", json={"token": tok}).status_code == 403  # 用一次就失效

    # 還沒有通行金鑰：只能登記，其他都不行
    st = out.get("/api/auth").json()
    assert st["paired"] is False and st["passkey"] is True and st["enroll"] is True
    assert out.get("/api/auth/devices").status_code == 401
    assert out.post("/api/passkeys/reverify").status_code == 401
    k = enroll(out)
    assert out.get("/api/auth").json()["paired"] is True  # 登記時按過指紋，算驗過
    assert out.get("/api/auth/devices").status_code == 200
    new = next(d for d in mod.auth.devices if d["id"] != src["id"])
    assert new["remote"] is True and "boot_until" not in new

    # 驗證過期後：用剛登記的那一把
    new["pk_at"] = 0
    assert out.get("/api/auth").json() == {"paired": False, "outside": True, "device": None, "can_send": False, "locked_for": 0, "passkey": True, "enroll": False, "push": False,
                                                 "idle_s": mod.passkeys.minutes * 60}
    opts = out.post("/api/passkeys/auth/options").json()
    assert out.post("/api/passkeys/auth", json={"credential": k.get(opts)}).status_code == 200


def test_api_handoff_window_closes_and_needs_remote_flag(mod):
    vpn, _token, src = paired(mod, HOME, "https://10.0.2.5:8443")
    out = mk(mod, OUT)
    out.post("/api/auth/handoff/claim", json={"token": vpn.post("/api/auth/handoff").json()["token"]})
    new = next(d for d in mod.auth.devices if d["id"] != src["id"])
    new["boot_until"] = 1  # 超過 10 分鐘
    assert out.get("/api/auth").json()["enroll"] is False
    assert out.post("/api/passkeys/register/options").status_code == 401

    # 來源那台沒有核准在外面用：換過去的也不能在外面用
    mod.auth.set_remote(src["id"], False)
    out2 = mk(mod, OUT)
    out2.post("/api/auth/handoff/claim", json={"token": vpn.post("/api/auth/handoff").json()["token"]})
    st = out2.get("/api/auth").json()
    assert st["paired"] is False and "passkey" not in st
    assert out2.post("/api/passkeys/register/options").status_code == 401


def test_handoff_expires(data_dir):
    from plughub.auth import HANDOFF_TTL, Auth

    clock = Clock()
    a = Auth(data_dir, clock=clock)
    tok = a.handoff_new(None)
    clock.t += HANDOFF_TTL + 1
    assert a.handoff_claim(tok) is None


def test_api_removing_a_key_locks_devices_it_verified(mod):
    home, token, dev = paired(mod, HOME)
    k1 = enroll(home)
    k2 = enroll(home)  # 第二把（這台現在算是用 k2 驗的）
    out = mk(mod, OUT)
    out.cookies.set("plughub_token", token)
    assert out.get("/api/auth/devices").status_code == 200
    # 移除別的那一把：不受影響
    assert home.delete(f"/api/passkeys/{b64(k1.id)}").status_code == 200
    assert out.get("/api/auth/devices").status_code == 200
    # 移除驗過這台的那一把：馬上進不來，不用等 30 天
    assert home.delete(f"/api/passkeys/{b64(k2.id)}").status_code == 200
    assert out.get("/api/auth/devices").status_code == 401 and "pk_at" not in dev


def test_api_old_verification_without_key_is_dropped(mod):
    _home, _token, dev = paired(mod, HOME)
    dev["pk_at"] = 1  # 以前的版本沒記是哪一把驗的
    mod._pk_prune()
    assert "pk_at" not in dev


def test_api_trusted_device_lets_phone_enroll_outside(mod):
    """人在外面、手機沒有通行金鑰：已經信任的裝置點頭，手機 10 分鐘內可以自己新增。"""
    pc, _t, _pcdev = paired(mod, HOME)
    phone, _token, dev = paired(mod, OUT)
    assert phone.get("/api/auth").json()["enroll"] is False
    assert phone.post("/api/passkeys/register/options").status_code == 401
    assert phone.post(f"/api/passkeys/allow/{dev['id']}").status_code == 401  # 不能自己准自己
    assert pc.post("/api/passkeys/allow/nope").status_code == 404
    assert pc.post(f"/api/passkeys/allow/{dev['id']}").json()["ok"] and "允許新增通行金鑰" in mod.sent
    assert next(d for d in pc.get("/api/auth/devices").json()["devices"] if d["id"] == dev["id"])["boot"] is True
    assert phone.get("/api/auth").json()["enroll"] is True
    assert phone.get("/api/auth/devices").status_code == 401  # 還是只能新增
    enroll(phone)
    assert phone.get("/api/auth/devices").status_code == 200


def test_api_devices_show_key_and_twin(mod):
    """畫面照裝置顯示：哪台有通行金鑰、哪兩筆是同一台。"""
    vpn, _t, src = paired(mod, HOME, "https://10.0.2.5:8443")
    out = mk(mod, OUT)
    out.post("/api/auth/handoff/claim", json={"token": vpn.post("/api/auth/handoff").json()["token"]})
    k = enroll(out)
    devs = {d["name"]: d for d in vpn.get("/api/auth/devices").json()["devices"]}
    twin = devs["Pixel 手機（網址）"]
    assert twin["from"] == src["id"] and twin["key"] is True and devs["Pixel 手機"]["key"] is False and devs["Pixel 手機"]["from"] is None
    assert mod.passkeys.keys[0]["device"] == twin["id"]
    # 移除那台的通行金鑰：它馬上要重新設定
    assert vpn.delete("/api/passkeys/device/nope").status_code == 404
    assert vpn.delete(f"/api/passkeys/device/{twin['id']}").json()["ok"]
    assert mod.passkeys.keys == [] and out.get("/api/auth/devices").status_code == 401
    assert next(d for d in vpn.get("/api/auth/devices").json()["devices"] if d["id"] == twin["id"])["key"] is False


def test_old_handoff_records_are_linked_by_name(data_dir):
    import json as _json

    from plughub.auth import Auth

    (data_dir / "auth.json").write_text(_json.dumps({"devices": [
        {"id": "a", "name": "放公司DELL", "hash": "x", "created": 1, "last_seen": 1},
        {"id": "b", "name": "放公司DELL（網址）", "hash": "y", "created": 2, "last_seen": 2},
        {"id": "c", "name": "孤單（網址）", "hash": "z", "created": 3, "last_seen": 3}]}), "utf-8")
    pub = {d["id"]: d["from"] for d in Auth(data_dir).public()}
    assert pub == {"a": None, "b": "a", "c": None}


def test_api_invite_new_device_from_outside(mod):
    """手機的配對被移除、人在外面：用已經信任的裝置產生 QR code，手機掃了就加回來，再自己新增通行金鑰。"""
    pc, _t, _d = paired(mod, HOME)
    assert pc.post("/api/auth/invite", json={"base": "https://evil.example"}).status_code == 400
    r = pc.post("/api/auth/invite", json={"base": ORIGIN, "name": "Eric 手機"})
    assert r.status_code == 200 and r.json()["qr"].lstrip().startswith("<?xml") and r.json()["expires_in"] == 300
    token = r.json()["url"].split("handoff=")[1].split("#")[0]

    stranger = mk(mod, OUT)
    assert stranger.post("/api/auth/invite", json={"base": ORIGIN}).status_code == 401  # 外面的陌生人不能自己邀請
    assert stranger.post("/api/auth/handoff/claim", json={"token": token}).status_code == 200
    assert "有新裝置配對" in mod.sent
    new = next(d for d in mod.auth.devices if d["name"] == "Eric 手機")
    assert new["remote"] is True and new["from"] is None  # 是一台新裝置，不是誰的另一筆
    st = stranger.get("/api/auth").json()
    assert st["passkey"] is True and st["enroll"] is True  # 進來前還是要新增通行金鑰
    assert stranger.get("/api/auth/devices").status_code == 401
    enroll(stranger)
    assert stranger.get("/api/auth/devices").status_code == 200
    assert mk(mod, OUT).post("/api/auth/handoff/claim", json={"token": token}).status_code == 403  # 只能用一次


def test_invite_expires_and_names_from_browser(data_dir):
    from plughub.auth import INVITE_TTL, Auth

    clock = Clock()
    a = Auth(data_dir, clock=clock)
    tok = a.invite_new()
    clock.t += INVITE_TTL - 1
    _new, dev = a.handoff_claim(tok, "Mozilla/5.0 (Linux; Android 16; Pixel 11)")
    assert dev["name"] == "Android 手機" and dev["remote"] is True
    tok = a.invite_new("x")
    clock.t += INVITE_TTL + 1
    assert a.handoff_claim(tok) is None


def test_api_handoff_keeps_camera_permission_but_invite_does_not(mod):
    vpn, _t, src = paired(mod, HOME, "https://10.0.2.5:8443")
    mod.hub.cameras.viewers = [src["id"]]
    out = mk(mod, OUT)
    out.post("/api/auth/handoff/claim", json={"token": vpn.post("/api/auth/handoff").json()["token"]})
    twin = next(d for d in mod.auth.devices if d.get("from") == src["id"])
    assert twin["id"] in mod.hub.cameras.viewers  # 同一台自己帶過來的：照舊能看
    new = mk(mod, OUT)
    new.post("/api/auth/handoff/claim", json={"token": vpn.post("/api/auth/invite", json={"base": ORIGIN}).json()["url"].split("handoff=")[1].split("#")[0]})
    invited = mod.auth.devices[-1]
    assert invited["from"] is None and invited["id"] not in mod.hub.cameras.viewers  # 邀請來的新裝置：要另外開權限
    # 手動把兩筆合併，不會因此拿到看攝影機的權限
    assert vpn.patch(f"/api/auth/devices/{invited['id']}", json={"from": None}).status_code == 200
    assert invited["id"] not in mod.hub.cameras.viewers
