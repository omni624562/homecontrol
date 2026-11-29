"""新款插座的 TP-Link 帳號密碼：加密存、不回傳、找插座時帶上、要帳密的插座記下來。"""

import asyncio
import json
import sys

from kasa import AuthenticationError

from test_api_auth import client  # noqa: F401


def login(app_module, client):
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    client.cookies.set("plughub_token", token)


def test_store_encrypted_and_never_returned(app_module, client, data_dir, monkeypatch):
    login(app_module, client)
    hub = app_module.hub
    seen = []

    async def fake(**kw):
        seen.append(kw.get("credentials"))
        return {}

    monkeypatch.setattr(sys.modules["plughub.hub"].Discover, "discover", fake)
    assert client.get("/api/kasa/auth").json() == {"set": False, "username": "", "broken": False, "need": []}
    assert client.put("/api/kasa/auth", json={"username": "不是信箱", "password": "x"}).status_code == 400
    r = client.put("/api/kasa/auth", json={"username": "someone@example.com", "password": "s3cret-pw"})
    assert r.status_code == 200 and r.json()["set"] is True and r.json()["username"] == "so…@example.com"
    assert "s3cret-pw" not in r.text
    raw = (data_dir / "kasa_auth.json").read_text("utf-8")
    assert "s3cret-pw" not in raw and json.loads(raw)["username"] == "someone@example.com"
    # 存好馬上重新找插座，而且帶著帳密
    assert seen[-1].username == "someone@example.com" and seen[-1].password == "s3cret-pw"
    assert hub.kasa_auth.credentials().password == "s3cret-pw"
    assert client.put("/api/kasa/auth", json={"username": "", "password": ""}).json()["set"] is False
    assert hub.kasa_auth.credentials() is None


def test_plug_needing_login_is_listed(app_module, monkeypatch):
    hub = app_module.hub

    class Dev:
        mac, host, model, alias = "AA:BB:CC:00:00:01", "10.9.9.9", "EP25", "新插座"

        async def update(self):
            raise AuthenticationError("要登入")

        async def disconnect(self):
            pass

    async def fake(**kw):
        return {"10.9.9.9": Dev()}

    monkeypatch.setattr(sys.modules["plughub.hub"].Discover, "discover", fake)
    asyncio.run(hub.discover())
    assert hub.kasa_auth.status()["need"] == [{"host": "10.9.9.9", "model": "EP25"}]
    assert not hub.plugs
